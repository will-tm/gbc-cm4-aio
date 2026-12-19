"""The Orange Pi CM4 machine's buttons, power latch and clock, via QMP and qtest."""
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
I2C0, GPIO0, PMIC, PMIC_INT = 0xfdd40000, 0xfdd60000, 0x20, 3


class OrangePi(unittest.TestCase):
    def test_controls(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                    '-M', 'gbc-opi-cm4-aio', '-display', 'none', '-serial', 'none',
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

    def clock(self, date):
        """The PMIC's registers at date, and its alarm two seconds later"""
        args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                '-M', 'gbc-opi-cm4-aio', '-display', 'none', '-serial', 'none',
                '-monitor', 'none', '-rtc', f'base={date}T12:34:56,clock=vm',
                '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null']
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as proc:
            def qt(line):
                proc.stdin.write(line + '\n')
                proc.stdin.flush()
                reply = proc.stdout.readline().split()
                self.assertTrue(reply and reply[0] == 'OK', (line, reply))
                return int(reply[1], 0) if len(reply) > 1 else None

            def i2c(con, **regs):
                for value in (1 | con | 1 << 3, 1 | con):      # START, then none
                    qt(f'writel {I2C0:#x} {value:#x}')
                for reg, value in regs.items():
                    qt(f'writel {I2C0 + int(reg[1:], 16):#x} {value:#x}')
                qt(f'writel {I2C0:#x} {1 | con | 1 << 4:#x}')  # STOP

            def write(reg, *values):
                data = int.from_bytes(bytes([PMIC << 1, reg, *values]), 'little')
                words = {f'r{0x100 + i * 4:x}': data >> 32 * i & 0xffffffff for i in range(3)}
                i2c(0, **words, r10=2 + len(values))

            def read(reg, n):
                i2c(1 << 1, r8=1 << 24 | PMIC << 1, rc=1 << 24 | reg, r14=n)
                words = [qt(f'readl {I2C0 + 0x200 + i * 4:#x}') for i in range((n + 3) // 4)]
                return b''.join(w.to_bytes(4, 'little') for w in words)[:n]

            def interrupt():
                return not qt(f'readl {GPIO0 + EXT_PORT:#x}') >> PMIC_INT & 1

            try:
                write(0x0d, 0xc0)               # latch the time
                now = read(0, 6)
                self.assertFalse(interrupt())
                write(0x07, now[0] + 2, *now[1:])
                write(0x0f, 1 << 3)             # alarm on
                qt('clock_step 1000000000')
                self.assertFalse(interrupt())
                qt('clock_step 1000000000')
                self.assertTrue(interrupt())
                self.assertEqual(read(0xf8, 1)[0], 1 << 5)
                write(0xf8, 1 << 5)
                self.assertFalse(interrupt())
                # Set the time that was read: the clock goes back to it
                write(0x0d, 0x81)
                write(0x00, *now)
                write(0x0d, 0x80)
                write(0x0d, 0xc0)
                self.assertEqual(read(0, 6), now)
                return now.hex(' ')
            finally:
                proc.kill()

    def test_clock(self):
        # Its November has 31 days, and it agreed with ours on 1 January 2016
        for date, registers in {'2016-01-01': '01 01 16', '2016-12-01': '31 11 16',
                                '2016-12-02': '01 12 16', '2026-06-15': '05 06 26',
                                '2026-12-11': '31 11 26', '2026-12-19': '08 12 26',
                                '2027-01-05': '25 12 26'}.items():
            with self.subTest(date):
                self.assertEqual(self.clock(date), '56 34 12 ' + registers)


if __name__ == '__main__':
    unittest.main()
