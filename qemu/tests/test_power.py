"""CM4 supply, core regulator and AVS tests on the firmware I2C bus."""
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BSC = 0xfe205e00
AVS = 0xfd5d2200


class Power(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / '.state'))
        vm = self.enterContext(subprocess.Popen([
            ROOT / 'qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
            '-display', 'none', '-monitor', 'none', '-serial', 'none',
            '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null',
            '-qmp', 'unix:monitor,server=on,wait=off'], cwd=tmp, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True))
        self.addCleanup(vm.kill)
        self.vm = vm
        self.qt('clock_step 1')
        mon = self.enterContext(socket.socket(socket.AF_UNIX))
        mon.settimeout(5)
        mon.connect(tmp + '/monitor')
        self.qmp = self.enterContext(mon.makefile('rwb', buffering=0))
        self.assertIn('QMP', json.loads(self.qmp.readline()))
        self.command('qmp_capabilities')
        self.write(BSC + 0x14, 5000)  # 100 kHz

    def command(self, name, **args):
        self.qmp.write(json.dumps(dict(execute=name, arguments=args)).encode() + b'\n')
        while True:
            result = json.loads(self.qmp.readline())
            self.assertNotIn('error', result)
            if 'return' in result:
                return result['return']

    def qt(self, cmd):
        self.vm.stdin.write(cmd + '\n')
        self.vm.stdin.flush()
        result = self.vm.stdout.readline().split()
        self.assertEqual(result[:1], ['OK'], cmd)
        if len(result) > 1:
            return int(result[1], 0)

    def write(self, addr, value):
        self.qt(f'writel {addr:#x} {value:#x}')

    def read(self, addr):
        return self.qt(f'readl {addr:#x}')

    def transfer(self, device, reg, value=None):
        self.write(BSC, 0x8010)
        self.write(BSC + 4, 0x302)
        self.write(BSC + 12, device)
        self.write(BSC + 8, 1 if value is None else 2)
        self.write(BSC + 16, reg)
        if value is not None:
            self.write(BSC + 16, value)
        self.write(BSC, 0x8080)
        if value is None:
            self.write(BSC, 0x8081)  # repeated START
        self.qt('clock_step 369999' if value is None else 'clock_step 279999')
        self.assertEqual(self.read(BSC + 4) & 0x303, 1)
        self.qt('clock_step 1')
        self.assertEqual(self.read(BSC + 4) & 0x303, 2)
        if value is None:
            return self.read(BSC + 16)

    def test_temperature(self):
        def temp():
            raw = self.read(AVS)
            self.assertEqual(raw & 0x10400, 0x10400)
            return 410040 - 487 * (raw & 0x3ff)

        cold = temp()
        self.assertAlmostEqual(cold, 25000, delta=244)
        self.qt('clock_step 30000000000')
        idle = temp()
        self.assertGreater(idle, cold)
        self.assertLess(idle, 44000)
        self.command('qom-set', path='/machine', property='ambient-mc', value=70000)
        self.assertEqual(temp(), idle)
        self.qt('clock_step 120000000000')
        hot = temp()
        self.assertGreater(hot, 80000)
        self.command('qom-set', path='/machine', property='ambient-mc', value=20000)
        self.qt('clock_step 60000000000')
        self.assertLess(temp(), hot)
        self.assertGreater(temp(), idle)
        self.write(AVS - 0x200 + 0x3c, 1)
        self.assertEqual(self.read(AVS), 0)
        self.write(AVS - 0x200 + 0x3c, 0)
        self.assertGreater(temp(), idle)

    def test_thermal_load(self):
        def temp():
            return 410040 - 487 * (self.read(AVS) & 0x3ff)

        self.qt('clock_step 240000000000')
        idle = temp()
        self.assertAlmostEqual(idle, 43800, delta=487)
        self.qt('set_irq_in /machine/soc/clkmon/avs gpu-busy 0 1')
        self.qt('clock_step 40000000000')
        active = temp()
        self.assertGreater(active, idle + 7000)
        self.assertLess(active, idle + 10000)
        self.qt('set_irq_in /machine/soc/clkmon/avs gpu-busy 0 0')
        self.qt('clock_step 40000000000')
        self.assertLess(temp(), active)
        self.assertGreater(temp(), idle)

    def test_core_rail(self):
        for step in (85, 97, 110):
            self.transfer(0x1e, 0x25, step)
            self.assertEqual(self.transfer(0x1e, 0x25), step)
            raw = self.read(AVS + 12)
            self.assertEqual(raw & 0x10400, 0x10400)
            self.assertAlmostEqual((raw & 1023) * 100571 / 8192, step * 100, delta=13)
            self.assertEqual(self.transfer(0x1b, 0), 0x10)

    def test_fifo_stretch(self):
        self.write(BSC + 12, 0x1e)
        self.write(BSC + 8, 1)
        self.write(BSC, 0x8080)
        self.qt('clock_step 1000000')
        self.assertEqual(self.read(BSC + 4) & 3, 1)
        # Address clocks elapsed, but the data byte still needs 9 clocks
        # after the CPU supplies it, followed by a one-clock STOP.
        self.write(BSC + 16, 5)
        self.qt('clock_step 99999')
        self.assertEqual(self.read(BSC + 4) & 3, 1)
        self.qt('clock_step 1')
        self.assertEqual(self.read(BSC + 4) & 3, 2)

    def test_supply_latch(self):
        def supply(uv):
            self.command('qom-set', path='/machine', property='supply-uv', value=uv)

        self.assertEqual(self.command('qom-get', path='/machine', property='supply-uv'), 5000000)
        supply(4750000)
        self.assertEqual(self.transfer(0x1b, 0), 0x10)
        supply(4500000)
        self.assertEqual(self.transfer(0x1b, 0), 0x30)
        self.transfer(0x1b, 0, 0x20)
        self.assertEqual(self.transfer(0x1b, 0), 0x30)
        supply(5000000)
        self.assertEqual(self.transfer(0x1b, 0), 0x30)
        self.transfer(0x1b, 0, 0x20)
        self.assertEqual(self.transfer(0x1b, 0), 0x10)


if __name__ == '__main__':
    unittest.main()
