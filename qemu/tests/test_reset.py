"""CM4 reset domains and repeated serial boots using disposable media."""
import json
import os
from pathlib import Path
import re
import selectors
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
QEMU = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'), '-M', 'gbc-cm4-aio',
        '-snapshot', '-display', 'none', '-monitor', 'none',
        '-qmp', 'unix:qmp,server=on,wait=off']


class Reset(unittest.TestCase):
    def launch(self, args):
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / '.state'))
        self.vm = self.enterContext(subprocess.Popen(QEMU + args, cwd=tmp,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE))
        self.addCleanup(self.vm.kill)
        self.sel = self.enterContext(selectors.DefaultSelector())
        self.sel.register(self.vm.stdout, selectors.EVENT_READ)
        sock = self.enterContext(socket.socket(socket.AF_UNIX))
        sock.settimeout(10)
        deadline = time.monotonic() + 10
        while True:
            try:
                sock.connect(tmp + '/qmp')
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() > deadline or self.vm.poll() is not None:
                    raise
                time.sleep(.05)
        self.qmp = self.enterContext(sock.makefile('rwb', buffering=0))
        self.assertIn('QMP', json.loads(self.qmp.readline()))
        self.resets = []
        self.command('qmp_capabilities')

    def command(self, cmd, **args):
        request = {'execute': cmd, 'arguments': args}
        self.qmp.write(json.dumps(request).encode() + b'\n')
        while True:
            msg = json.loads(self.qmp.readline())
            if msg.get('event') == 'RESET':
                self.resets.append(msg['data'])
            self.assertNotIn('error', msg)
            if 'return' in msg:
                return msg['return']

    def expect_reset(self, guest):
        deadline = time.monotonic() + 5
        while not self.resets and time.monotonic() < deadline:
            self.command('query-status')
        self.assertEqual([r['guest'] for r in self.resets], [guest], self.resets)
        self.resets.clear()

    def qtest(self, *args):
        self.launch(['-serial', 'none', '-accel', 'qtest', '-qtest', 'stdio',
                     '-qtest-log', '/dev/null', *args])

        def qt(cmd):
            self.vm.stdin.write(cmd.encode() + b'\n')
            self.vm.stdin.flush()
            words = self.vm.stdout.readline().split()
            self.assertEqual(words[:1], [b'OK'], cmd)
            if len(words) > 1:
                return int(words[1], 0)

        return qt

    def test_sd_media(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        card = Path(tmp) / 'card.img'
        with card.open('xb') as f:
            f.truncate(32 * 1024 * 1024)
        qt = self.qtest('-drive', f'if=sd,id=card,format=raw,file={card}')

        def cmd8():
            qt('writel 0xfe34002c 5')  # internal and SD clock
            qt('writel 0xfe340034 0x10001')  # complete and timeout
            qt('writel 0xfe340030 0xffffffff')
            qt('writel 0xfe340008 0x1aa')
            qt('writel 0xfe34000c 0x081a0000')
            qt('clock_step 1000000')
            return qt('readl 0xfe340030')

        self.assertEqual(cmd8(), 1)
        self.command('eject', device='card')
        self.assertEqual(cmd8(), 0x18000)
        self.command('system_reset')
        self.expect_reset(False)
        self.assertEqual(cmd8(), 0x18000)
        self.command('blockdev-change-medium', device='card', filename=str(card), format='raw')
        self.assertEqual(cmd8(), 1)
        self.assertEqual(qt('readl 0xfe340010'), 0x1aa)

    def test_sd_adma_yield(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        card = Path(tmp) / 'card.img'
        with card.open('xb') as f:
            f.write(b'A' * 512 + b'B' * 512)
            f.truncate(32 * 1024 * 1024)
        qt = self.qtest('-drive', f'if=sd,format=raw,file={card}')

        def cmd(index, arg=0, flags=0x1a):
            qt('writel 0xfe340030 0xffffffff')
            qt(f'writel 0xfe340008 {arg}')
            qt(f'writel 0xfe34000c {(index << 24) | (flags << 16)}')
            qt('clock_step 1000000')
            self.assertEqual(qt('readl 0xfe340030'), 1)
            return qt('readl 0xfe340010')

        qt('writel 0xfe34002c 5')
        qt('writel 0xfe340034 0xffffffff')
        cmd(0, flags=0)
        cmd(8, 0x1aa)
        cmd(55)
        cmd(41, 0x40ff8000, 2)
        cmd(2, flags=9)
        cmd(7, cmd(3) & 0xffff0000)
        cmd(16, 512)
        qt('writel 0xfe340028 0xf10')  # ADMA2, 32-bit addresses
        qt('writel 0xfe340004 0x20200')  # two 512-byte blocks
        qt('writel 0xfe340058 0x10000')
        qt('writel 0x10000 0x2000021')
        qt('writel 0x10004 0x20000')
        qt('writel 0x10008 0x2000023')
        qt('writel 0x1000c 0x30000')
        qt('writel 0xfe340030 0xffffffff')
        qt('writel 0xfe340008 0')
        qt('writel 0xfe34000c 0x123a0033')  # CMD18, multiblock DMA
        qt('clock_step')  # command response and first descriptor
        self.assertEqual(qt('readl 0x201fc'), 0x41414141)
        self.assertEqual(qt('readl 0x30000'), 0)
        qt('clock_step 100')
        self.assertEqual(qt('readl 0x301fc'), 0x42424242)
        self.assertEqual(qt('readl 0xfe340030'), 3)

    def test_compare_reset(self):
        qt = self.qtest()
        for channel in range(4):
            qt(f'writel {0xfe00300c + 4 * channel} {10 + channel}')
        qt('clock_step 11000')
        self.assertEqual(qt('readl 0xfe003000'), 3)
        qt('writel 0xfe003000 1')
        self.assertEqual(qt('readl 0xfe003000'), 2)
        self.command('system_reset')
        self.expect_reset(False)
        self.assertEqual(qt('readl 0xfe003000'), 0)
        qt('clock_step 2000')
        self.assertEqual(qt('readl 0xfe003000'), 0)
        qt('writel 0xfe003018 14')
        qt('clock_step 1000')
        self.assertEqual(qt('readl 0xfe003000'), 8)

    def test_watchdog(self):
        qt = self.qtest()
        self.assertEqual(qt('readl 0xfe100020'), 0x20)
        qt('writel 0xfe100020 0x5a000557')  # partition and tryboot
        qt('writel 0xfe100024 0x5a000040')  # 64 ticks at 65536 Hz
        qt('writel 0xfe10001c 0x5a000020')
        qt('clock_step 500000')
        qt('writel 0xfe100024 0x5a000080')  # reload, cancel original deadline
        qt('clock_step 1953124')
        self.assertEqual(qt('readl 0xfe100024'), 1)
        qt('clock_step 1')
        self.expect_reset(True)
        self.assertEqual(qt('readl 0xfe100020'), 0x577)
        self.assertEqual(qt('readl 0xfe100024'), 0)
        self.command('system_reset')
        self.expect_reset(False)
        self.assertEqual(qt('readl 0xfe100020'), 0x20)

    def expect(self, marker, seconds):
        deadline = time.monotonic() + seconds
        data = b''
        while time.monotonic() < deadline and self.sel.select(max(0, deadline - time.monotonic())):
            chunk = os.read(self.vm.stdout.fileno(), 4096)
            if not chunk:
                break
            data = (data + chunk)[-32768:]
            if marker in data:
                return data
        self.fail(f'No {marker!r}: {data[-800:]!r}')

    @unittest.skipUnless(os.getenv('GBC_SESSION_SD'), 'requires a ttyS0 review card')
    def test_repeated_login(self):
        card = Path(os.environ['GBC_SESSION_SD']).resolve(strict=True)
        self.launch(['-serial', 'null', '-serial', 'stdio',
                     '-drive', f'if=mtd,format=raw,file={ROOT}/.state/pieeprom.bin',
                     '-drive', f'if=sd,format=raw,file={card}'])
        prompt = b'[root@BATOCERA /userdata/system]#'
        boots = []
        for phase in (b'console [ttyS0] enabled', b'LCD init finished', prompt, prompt):
            self.expect(phase, 600 if phase == prompt else 180)
            if phase == prompt:
                self.vm.stdin.write(b'cat /proc/sys/kernel/random/boot_id; uname -r\r')
                self.vm.stdin.flush()
                reply = self.expect(prompt, 30)
                self.assertIn(b'6.6.20-v8', reply)
                ids = re.findall(rb'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', reply)
                self.assertEqual(len(ids), 1, reply[-500:])
                boots.extend(ids)
            if len(boots) < 2:
                self.command('system_reset')
                self.expect_reset(False)
        self.assertNotEqual(*boots)


if __name__ == '__main__':
    unittest.main()
