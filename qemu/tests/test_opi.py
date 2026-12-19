"""The Orange Pi CM4 machine's buttons and power latch, via QMP and qtest."""
from pathlib import Path
import json
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GRF = 0xfdc60000
GPIO = {3: 0xfe760000, 4: 0xfe770000}
DR, DDR, EXT_PORT = 0x00, 0x08, 0x70
# hardware/board-map.md: bank and line
KEYS = {'up': (4, 3), 'down': (4, 4), 'left': (4, 1), 'right': (4, 6),
        'a': (3, 29), 'b': (4, 16), 'x': (4, 8), 'y': (4, 7),
        'start': (3, 22), 'select': (4, 19),
        'nav_up': (4, 10), 'nav_down': (4, 0), 'nav_click': (4, 2)}
POWER_SWITCH, POWER_HOLD = (4, 5), (4, 11)


class OrangePi(unittest.TestCase):
    def test_controls(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                    '-M', 'gbc-aio-opi-cm4', '-display', 'none', '-serial', 'none',
                    '-no-shutdown', '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null',
                    '-qmp', 'unix:monitor,server=on,wait=off']
            with subprocess.Popen(args, cwd=tmp, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    self.drive(proc, tmp + '/monitor')
                finally:
                    proc.kill()

    def drive(self, proc, monitor):
        def qt(line):
            proc.stdin.write(line + '\n')
            proc.stdin.flush()
            reply = proc.stdout.readline().split()
            self.assertTrue(reply and reply[0] == 'OK', (line, reply))
            return int(reply[1], 0) if len(reply) > 1 else None

        def level(pin):
            return qt(f'readl {GPIO[pin[0]] + EXT_PORT:#x}') >> pin[1] & 1

        def pull_up(pin):
            reg = GRF + 0x80 + (pin[0] - 1) * 0x10 + pin[1] // 8 * 4
            shift = pin[1] % 8 * 2
            qt(f'writel {reg:#x} {3 << shift + 16 | 1 << shift:#x}')

        def set_bit(reg, pin, value):
            addr = GPIO[pin[0]] + reg + pin[1] // 16 * 4
            bit = 1 << pin[1] % 16
            qt(f'writel {addr:#x} {bit << 16 | (bit if value else 0):#x}')

        qt('clock_step 1')
        with socket.socket(socket.AF_UNIX) as mon:
            mon.settimeout(5)
            mon.connect(monitor)
            with mon.makefile('rb') as f:
                self.assertIn('QMP', json.loads(f.readline()))

                def command(cmd, **kw):
                    mon.sendall(json.dumps({'execute': cmd, 'arguments': kw}).encode() + b'\n')
                    while True:
                        result = json.loads(f.readline())
                        self.assertNotIn('error', result)
                        if 'return' in result:
                            return result['return']

                command('qmp_capabilities')
                for pin in KEYS.values():
                    pull_up(pin)
                for name, pin in KEYS.items():
                    for down in (True, False):
                        command('qom-set', path='/machine', property='key-' + name, value=down)
                        low = {k for k, p in KEYS.items() if not level(p)}
                        self.assertEqual(low, {name} if down else set())

                # SW1 grounds its pin; the latch holds the rails once it opens
                switch = dict(path='/machine', property='power-switch')
                self.assertTrue(command('qom-get', **switch))
                self.assertFalse(level(POWER_SWITCH))
                set_bit(DR, POWER_HOLD, 1)
                set_bit(DDR, POWER_HOLD, 1)
                command('qom-set', **switch, value=False)
                self.assertTrue(level(POWER_SWITCH))
                self.assertTrue(command('query-status')['running'])
                set_bit(DR, POWER_HOLD, 0)
                for _ in range(20):
                    if command('query-status')['status'] == 'shutdown':
                        break
                else:
                    self.fail('the latch did not cut power')


if __name__ == '__main__':
    unittest.main()
