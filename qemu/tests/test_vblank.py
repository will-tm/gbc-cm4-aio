"""Pixel valve 1 vertical front porch timing at the JDI panel's pixel clock."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class VBlank(unittest.TestCase):
    def test_panel_cadence(self):
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-cm4-aio',
                '-display', 'none', '-serial', 'none', '-monitor', 'none',
                '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null']
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as vm:
            def qt(line):
                vm.stdin.write(line + '\n')
                vm.stdin.flush()
                words = vm.stdout.readline().split()
                self.assertEqual(words[:1], ['OK'], line)
                if len(words) > 1:
                    return int(words[1], 0)

            try:
                epoch = qt('clock_step 1000')
                qt('writel 0xfe207000 1')
                qt('writel 0xfe207004 1')
                for frame in range(1, 121):
                    edge = epoch + (frame * 1_000_000_000 + 59) // 60
                    qt(f'clock_set {edge - 1}')
                    self.assertEqual(qt('readl 0xfe207028') & 128, 0, frame)
                    qt('clock_step 1')
                    self.assertEqual(qt('readl 0xfe207028') & 128, 128, frame)
                    qt('writel 0xfe207028 128')
                qt('writel 0xfe207004 0')
                qt('clock_step 1000000000')
                self.assertEqual(qt('readl 0xfe207028') & 128, 0)
            finally:
                vm.kill()


if __name__ == '__main__':
    unittest.main()
