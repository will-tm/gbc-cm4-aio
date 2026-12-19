"""Battery, MCP73871 charger and MAX17048 gauge, via QMP and qtest."""
from pathlib import Path
import json
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

BSC1 = 0xfe804000   # I2C1 on GPIO2/3
C, S, DLEN, A, FIFO = 0x0, 0x4, 0x8, 0xc, 0x10
C_I2CEN, C_ST, C_CLEAR, C_READ, C_INTD = 1 << 15, 1 << 7, 3 << 4, 1, 1 << 8
S_DONE, S_ERR = 1 << 1, 1 << 8
GPLEV0 = 0xfe200034
LED_3V3, LED_PG, LED_CHG, LED_FULL = 1, 1 << 4, 1 << 5, 1 << 6
HOUR = 3600 * 10**9


class Battery(unittest.TestCase):
    def test_battery(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                    '-M', 'gbc-rpi-cm4-aio', '-display', 'none', '-serial', 'none',
                    '-no-shutdown', '-accel', 'qtest', '-qtest', 'stdio',
                    '-qtest-log', '/dev/null',
                    '-qmp', 'unix:monitor,server=on,wait=off']
            with subprocess.Popen(args, cwd=tmp, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    self.run_checks(proc, tmp)
                finally:
                    proc.kill()

    def run_checks(self, proc, tmp):
        def qt(line):
            proc.stdin.write(line + '\n')
            proc.stdin.flush()
            reply = proc.stdout.readline().split()
            self.assertTrue(reply and reply[0] == 'OK', (line, reply))
            return int(reply[1], 0) if len(reply) > 1 else None

        qt('clock_step 1')
        with socket.socket(socket.AF_UNIX) as mon:
            mon.settimeout(5)
            mon.connect(tmp + '/monitor')
            f = mon.makefile('rb')
            self.assertIn('QMP', json.loads(f.readline()))

            def command(cmd, **kw):
                mon.sendall(json.dumps({'execute': cmd, 'arguments': kw}).encode() + b'\n')
                while True:
                    result = json.loads(f.readline())
                    self.assertNotIn('error', result)
                    if 'return' in result:
                        return result['return']

            def prop(name, value=None):
                if value is None:
                    return command('qom-get', path='/machine', property=name)
                return command('qom-set', path='/machine', property=name, value=value)

            def transfer(addr, data=b'', read=0):
                """One BSC1 transfer; returns the bytes read."""
                qt(f'writel 0x{BSC1 + S:x} 0x{S_DONE | S_ERR:x}')
                qt(f'writel 0x{BSC1 + C:x} 0x{C_CLEAR:x}')
                qt(f'writel 0x{BSC1 + A:x} 0x{addr:x}')
                qt(f'writel 0x{BSC1 + DLEN:x} {len(data) or read}')
                for byte in data:
                    qt(f'writel 0x{BSC1 + FIFO:x} 0x{byte:x}')
                qt(f'writel 0x{BSC1 + C:x} 0x{C_I2CEN | C_ST | (C_READ if read else 0):x}')
                qt('clock_step 2000000')
                status = qt(f'readl 0x{BSC1 + S:x}')
                self.assertTrue(status & S_DONE, hex(status))
                self.assertFalse(status & S_ERR, hex(status))
                return bytes(qt(f'readl 0x{BSC1 + FIFO:x}') & 0xff for _ in range(read))

            def reg(r, value=None):
                if value is None:
                    transfer(0x36, bytes([r]))
                    hi, lo = transfer(0x36, read=2)
                    return hi << 8 | lo
                transfer(0x36, bytes([r, value >> 8, value & 0xff]))

            command('qmp_capabilities')
            # GPIO6 (ALRT) pulled up, as R? on the board
            qt('writel 0xfe2000e4 0x1000')

            self.assertEqual(reg(0x08), 0x0012)               # VERSION

            # Linux's write-then-read with its read ST 2 ms late: the master
            # holds SCL after the write, so the read is a repeated start
            # with no DONE latched in between.
            qt(f'writel 0x{BSC1 + S:x} 0x{S_DONE | S_ERR:x}')
            qt(f'writel 0x{BSC1 + C:x} 0x{C_CLEAR:x}')
            qt(f'writel 0x{BSC1 + A:x} 0x36')
            qt(f'writel 0x{BSC1 + DLEN:x} 1')
            qt(f'writel 0x{BSC1 + FIFO:x} 0x08')
            qt(f'writel 0x{BSC1 + C:x} 0x{C_I2CEN | C_ST:x}')
            qt('clock_step 2000000')
            qt(f'writel 0x{BSC1 + DLEN:x} 2')
            qt(f'writel 0x{BSC1 + C:x} 0x{C_I2CEN | C_ST | C_READ | C_INTD:x}')
            self.assertFalse(qt(f'readl 0x{BSC1 + S:x}') & S_DONE)
            qt('clock_step 2000000')
            status = qt(f'readl 0x{BSC1 + S:x}')
            self.assertTrue(status & S_DONE and not status & S_ERR, hex(status))
            self.assertEqual([qt(f'readl 0x{BSC1 + FIFO:x}') & 0xff
                              for _ in range(2)], [0x00, 0x12])
            self.assertEqual(reg(0x0c), 0x971c)               # CONFIG reset
            self.assertTrue(reg(0x1a) & 0x0100)               # STATUS.RI
            reg(0x1a, 0)
            self.assertFalse(reg(0x1a) & 0x0100)

            # A half-charged cell under the CM4's idle load, no VBUS
            prop('battery-soc', 50)
            qt('clock_step 300000000')
            self.assertIn(reg(0x04) >> 8, (49, 50))            # draining under load
            vcell = reg(0x02) * 78.125 / 1e6
            self.assertTrue(3.70 < vcell < 3.84, vcell)       # OCV 3.84 V less I*R
            self.assertLess(prop('battery-ua'), -400000)
            self.assertTrue(reg(0x16) & 0x8000)               # CRATE negative
            leds = prop('leds')
            self.assertTrue(leds & LED_3V3)
            self.assertFalse(leds & (LED_PG | LED_CHG | LED_FULL))

            # USB-C in: ~PG and STAT1 light; the cell charges
            prop('usb-vbus', True)
            qt('clock_step 300000000')
            leds = prop('leds')
            self.assertTrue(leds & LED_PG and leds & LED_CHG, hex(leds))
            self.assertGreater(prop('battery-ua'), 900000)    # 1 A fast charge
            self.assertFalse(reg(0x16) & 0x8000)              # CRATE positive

            # Charged: CV taper to the 10 mA termination, STAT2 lights
            prop('battery-soc', 97)
            qt(f'clock_step {2 * HOUR}')
            leds = prop('leds')
            self.assertTrue(leds & LED_FULL and not leds & LED_CHG, hex(leds))
            self.assertEqual(prop('battery-ua'), 0)
            prop('usb-vbus', False)
            qt('clock_step 300000000')
            self.assertFalse(prop('leds') & (LED_PG | LED_CHG | LED_FULL))

            # Low SOC alert: ATHD 22 sets a 10% threshold; ALRT pulls GPIO6
            reg(0x0c, 0x9716)
            self.assertTrue(qt(f'readl 0x{GPLEV0:x}') & (1 << 6))
            prop('battery-soc', 9)
            qt('clock_step 300000000')
            self.assertTrue(reg(0x1a) & 0x1000)               # STATUS.HD
            self.assertTrue(reg(0x0c) & 0x0020)               # CONFIG.ALRT
            self.assertFalse(qt(f'readl 0x{GPLEV0:x}') & (1 << 6))
            reg(0x1a, 0)
            reg(0x0c, 0x9716)
            self.assertTrue(qt(f'readl 0x{GPLEV0:x}') & (1 << 6))

            # A SoC reset keeps the rails up: the gauge keeps its state
            command('system_reset')
            qt('clock_step 1000000')
            self.assertFalse(reg(0x1a) & 0x0100)
            self.assertEqual(reg(0x0c), 0x9716)

            # An empty cell browns the board out
            prop('battery-soc', 0)
            qt('clock_step 300000000')
            self.assertEqual(command('query-status')['status'], 'shutdown')
            self.assertFalse(prop('leds') & LED_3V3)

            # Nothing to start from: the board stays dark, nothing runs
            command('system_reset')
            command('cont')
            qt('clock_step 1000000')
            self.assertFalse(prop('leds') & LED_3V3)
            self.assertFalse(qt('readl 0xfe00b000') & (1 << 12))  # ARM held

            # VBUS with SW1 closed brings it up by itself; the gauge
            # resets with the 3.3 V rail
            prop('usb-vbus', True)
            qt('clock_step 1000000')
            self.assertEqual(command('query-status')['status'], 'running')
            self.assertTrue(prop('leds') & LED_3V3)
            self.assertTrue(reg(0x1a) & 0x0100)
            self.assertEqual(reg(0x0c), 0x971c)


if __name__ == '__main__':
    unittest.main()
