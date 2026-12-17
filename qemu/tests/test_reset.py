"""CM4 reset domains and repeated serial boots using disposable media."""
import json
from pathlib import Path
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

    def command(self, cmd):
        self.qmp.write(json.dumps({'execute': cmd}).encode() + b'\n')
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

    def test_watchdog(self):
        self.launch(['-serial', 'none', '-accel', 'qtest', '-qtest', 'stdio',
                     '-qtest-log', '/dev/null'])

        def qt(cmd):
            self.vm.stdin.write(cmd.encode() + b'\n')
            self.vm.stdin.flush()
            words = self.vm.stdout.readline().split()
            self.assertEqual(words[:1], [b'OK'], cmd)
            if len(words) > 1:
                return int(words[1], 0)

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



if __name__ == '__main__':
    unittest.main()
