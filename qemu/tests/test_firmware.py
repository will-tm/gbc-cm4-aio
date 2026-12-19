"""Stock EEPROM and Batocera SD boot through the VC4 firmware handoff."""

import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
EEPROM = ROOT / '.state/pieeprom.bin'
# A firmware-only card (tools/firmware_card.py) boots no kernel
FIRMWARE_ONLY = bool(os.environ.get('GBC_FIRMWARE_SD'))
SD = Path(os.environ.get('GBC_FIRMWARE_SD') or ROOT / '.state/sd.img')


@unittest.skipUnless(EEPROM.exists() and SD.exists(),
                     'needs .state/pieeprom.bin (run.sh fetches it) and a card: '
                     '.state/sd.img, or GBC_FIRMWARE_SD')
class FirmwareBoot(unittest.TestCase):
    machine = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
                '-snapshot', '-display', 'none', '-serial', 'none',
                '-drive', f'if=mtd,format=raw,file={EEPROM}',
                '-drive', f'if=sd,format=raw,file={SD}']

    def test_start4(self):
        args = self.machine + ['-monitor', 'none',
                '-trace', 'bcm2711_vpu_batch', '-trace', 'bcm2711_vpu_irq',
                '-d', 'guest_errors,unimp']
        # The 76 MiB split places the firmware's secure entry segment at
        # 0xfec00200 and its main text in the 0x3ec... cache alias.
        stages = iter([rb'pc 0x80000200', rb'pc 0xfec0[01][0-9a-f]{3}',
                       rb'pc 0x3ec[0-9a-f]{5}', rb'core 0 takes VC interrupt 0 '])
        expected = next(stages)
        with subprocess.Popen(args, cwd=ROOT, stderr=subprocess.PIPE) as proc, \
                selectors.DefaultSelector() as sel:
            try:
                sel.register(proc.stderr, selectors.EVENT_READ)
                deadline = time.monotonic() + 60
                tail = b''
                while sel.select(max(0, deadline - time.monotonic())):
                    data = os.read(proc.stderr.fileno(), 65536)
                    if not data:
                        break
                    tail += data
                    if b'core 0 stopped' in tail:
                        self.fail(tail[-500:])
                    while match := re.search(expected, tail):
                        tail = tail[match.end():]
                        expected = next(stages, None)
                        if expected is None:
                            return
                    tail = tail[-1024:]
                self.fail(f'waiting for {expected!r}: {tail!r}')
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    @unittest.skipIf(FIRMWARE_ONLY, 'the card has no kernel')
    def test_linux(self):
        args = self.machine + ['-qmp', 'stdio', '-monitor', 'none']
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as proc:
            events = set()

            def command(name, **args):
                proc.stdin.write(json.dumps({'execute': name, 'arguments': args}) + '\n')
                proc.stdin.flush()
                while True:
                    line = proc.stdout.readline()
                    self.assertTrue(line, 'QEMU exited during ' + name)
                    reply = json.loads(line)
                    self.assertNotIn('error', reply)
                    if 'event' in reply:
                        events.add(reply['event'])
                    if 'return' in reply:
                        return reply['return']

            def monitor(cmd):
                return command('human-monitor-command', **{'command-line': cmd})

            try:
                self.assertIn('QMP', json.loads(proc.stdout.readline()))
                command('qmp_capabilities')
                # GICD_TYPER: 256 interrupt IDs and four CPU interfaces.
                typer = int(monitor('xp /1wx 0xff841004').split()[-1], 16)
                self.assertEqual(typer & 0xff, 0x67)
                def boot_to_panel():
                    deadline = time.monotonic() + 90
                    while time.monotonic() < deadline:
                        regs = monitor('info registers')
                        if 'NS EL1h' in regs and re.search(r'PC=ffff[0-9a-f]{12}', regs):
                            # arm64 Image magic in the kernel loaded by start4.
                            self.assertIn('0x644d5241', monitor('xp /1wx 0x200038'))
                            break
                        time.sleep(1)
                    else:
                        self.fail(regs[:1000])
                    # Only accept the driver-programmed panel path. A stock
                    # quiet boot may legitimately leave the pixels black.
                    with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
                        frame = Path(tmp) / 'panel.png'
                        while time.monotonic() < deadline:
                            command('screendump', filename=str(frame), format='png')
                            if command('qom-get', path='/machine/lcd', property='scanning'):
                                break
                            time.sleep(1)
                        else:
                            self.fail('DSI1 not scanning a lit LT031 panel')
                        png = frame.read_bytes()
                        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
                        self.assertEqual(png[16:24], (720).to_bytes(4, 'big') * 2)

                boot_to_panel()
                command('stop')
                events.discard('RESET')
                command('system_reset')
                deadline = time.monotonic() + 5
                while 'RESET' not in events and time.monotonic() < deadline:
                    command('query-status')
                self.assertIn('RESET', events)
                for cpu in range(4):
                    regs = command('human-monitor-command', **{
                        'command-line': 'info registers', 'cpu-index': cpu})
                    self.assertIn('PC=0000000000000000', regs, regs[:160])
                    self.assertIn('EL3h', regs)
                self.assertFalse(command('qom-get', path='/machine/lcd', property='scanning'))
                command('cont')
                boot_to_panel()
                command('quit')
                self.assertEqual(proc.wait(timeout=5), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()


if __name__ == '__main__':
    unittest.main()
