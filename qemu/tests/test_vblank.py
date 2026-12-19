"""Pixel valve 1 vertical front porch timing at the JDI panel's pixel clock."""
import mmap
from pathlib import Path
import struct
import tempfile
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class VBlank(unittest.TestCase):
    def test_panel_cadence(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        panel = Path(tmp) / 'scanout'
        with panel.open('x+b') as f:
            f.truncate(4 * 1024 * 1024)
            mirror = self.enterContext(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
                '-display', 'none', '-serial', 'none', '-monitor', 'none',
                '-object', f'memory-backend-file,id=panel,mem-path={panel},size=4M,share=on',
                '-global', 'bcm2711-dsi1.mirror=panel',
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
                qt('writel 0xfe200004 0x200')  # GPIO13 backlight
                qt('writel 0xfe20001c 0x2000')
                qt('writel 0xfe700000 1')
                qt('writel 0xfe700028 1')
                qt('writel 0xfe70004c 0x11')
                for cmd in (0x11, 0x29):
                    qt(f'writel 0xfe700008 {cmd << 8 | 5}')
                    qt('writel 0xfe700004 1')
                    qt('clock_step 10000')
                qt('writel 0xfe400000 0x80000000')
                qt('writel 0xfe400040 0x800002d0')
                qt('writel 0xfe404000 0x4800c007')
                qt('writel 0xfe404008 0x4000fff0')  # CTL2: fixed, opaque
                qt('writel 0xfe40400c 0x02d002d0')
                qt('writel 0xfe404014 0x100000')
                qt('writel 0xfe40401c 2880')
                qt('writel 0xfe404020 0x80000000')  # end of the list
                qt('writel 0xfe207010 720')
                qt('writel 0xfe207018 720')
                epoch = qt('clock_step 1000')
                qt('writel 0xfe207000 1')
                qt('writel 0xfe207004 1')
                for frame in range(1, 121):
                    qt(f'writel 0x100000 {0xab0000 + frame}')
                    edge = epoch + (frame * 1_000_000_000 + 59) // 60
                    qt(f'clock_set {edge - 1}')
                    self.assertEqual(qt('readl 0xfe207028') & 128, 0, frame)
                    qt('clock_step 1')
                    self.assertEqual(qt('readl 0xfe207028') & 128, 128, frame)
                    qt('writel 0xfe207028 128')
                    seq = struct.unpack_from('=I', mirror)[0]
                    self.assertEqual(seq, frame)
                    pixel = struct.unpack_from('=I', mirror, 4 + (seq & 1) * 720 * 720 * 4)[0]
                    self.assertEqual(pixel, 0xab0000 + frame)
                # A 640x576 plane at (37, 54) over the background fill
                qt('writel 0xfe400044 0x01123456')
                qt('writel 0xfe404004 0x00360025')
                qt('writel 0xfe40400c 0x02400280')
                edge = epoch + (121 * 1_000_000_000 + 59) // 60
                qt(f'clock_set {edge}')
                seq = struct.unpack_from('=I', mirror)[0]
                base = 4 + (seq & 1) * 720 * 720 * 4
                for x, y, rgb in [(0, 0, 0x123456), (36, 54, 0x123456),
                                  (37, 54, 0xab0078), (677, 54, 0x123456),
                                  (37, 630, 0x123456)]:
                    pixel = struct.unpack_from('=I', mirror, base + (y * 720 + x) * 4)[0]
                    self.assertEqual(pixel, rgb, (x, y))
                qt('writel 0xfe207028 128')
                # A 360x360 source scaled to the whole 720x720 panel:
                # CTL0 without unity, POS0, CTL2, POS1 (on screen), POS2
                # (source), context, pointer, its context, pitch.
                for k, word in enumerate([0x4c004007, 0, 0x4000fff0, 0x02d002d0,
                                          0x01680168, 0, 0x100000, 0, 1440,
                                          0, 0, 0, 0x80000000]):
                    qt(f'writel {0xfe404000 + 4 * k:#x} {word:#x}')
                for addr, rgb in [(0x100000, 0x808080), (0x100004, 0),
                                  (0x1005a0, 0), (0x1005a4, 0)]:
                    qt(f'writel {addr:#x} {rgb:#x}')
                edge = epoch + (122 * 1_000_000_000 + 59) // 60
                qt(f'clock_set {edge}')
                seq = struct.unpack_from('=I', mirror)[0]
                base = 4 + (seq & 1) * 720 * 720 * 4
                for x, y, rgb in [(0, 0, 0x808080), (1, 1, 0x484848)]:
                    pixel = struct.unpack_from('=I', mirror, base + (y * 720 + x) * 4)[0]
                    self.assertEqual(pixel, rgb, (x, y))
                qt('writel 0xfe207028 128')
                # Half-transparent premultiplied red (CTL2 pipeline alpha,
                # premultiplied) over an opaque blue plane
                planes = [0x4800c007, 0, 0x4000fff0, 0x02d002d0, 0, 0x100000, 0, 2880,
                          0x4800c007, 0, 0x2000fff0, 0x00010001, 0, 0x200000, 0, 4,
                          0x80000000]
                for k, word in enumerate(planes):
                    qt(f'writel {0xfe404000 + 4 * k:#x} {word:#x}')
                for addr, argb in [(0x100000, 0xff), (0x100004, 0xff), (0x200000, 0x80800000)]:
                    qt(f'writel {addr:#x} {argb:#x}')
                edge = epoch + (123 * 1_000_000_000 + 59) // 60
                qt(f'clock_set {edge}')
                seq = struct.unpack_from('=I', mirror)[0]
                base = 4 + (seq & 1) * 720 * 720 * 4
                for x, y, rgb in [(0, 0, 0x80007f), (1, 0, 0xff)]:
                    pixel = struct.unpack_from('=I', mirror, base + (y * 720 + x) * 4)[0]
                    self.assertEqual(pixel, rgb, (x, y))
                qt('writel 0xfe207028 128')
                qt('writel 0xfe207004 0')
                self.assertEqual(mirror[:4], bytes(4))
                qt('clock_step 1000000000')
                self.assertEqual(qt('readl 0xfe207028') & 128, 0)
            finally:
                vm.kill()


if __name__ == '__main__':
    unittest.main()
