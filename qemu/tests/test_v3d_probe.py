"""BCM2711 identity registers and shared hub/core interrupt line."""
import os
from pathlib import Path
import selectors
import struct
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
HUB = 0xfec00000
CORE = HUB + 0x4000


class V3DProbe(unittest.TestCase):
    extra = []
    @unittest.skipUnless(os.getenv('GBC_SESSION_SD'), 'needs a review card')
    def test_render_node(self):
        card = Path(os.environ['GBC_SESSION_SD']).resolve(strict=True)
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
                '-display', 'none', '-monitor', 'none', '-snapshot',
                '-serial', 'null', '-serial', 'stdio',
                '-drive', 'if=mtd,format=raw,file=.state/pieeprom.bin',
                '-drive', f'if=sd,format=raw,file={card}']
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as vm, selectors.DefaultSelector() as sel:
            sel.register(vm.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 600
            sent = False
            text = b''
            try:
                while sel.select(max(0, deadline - time.monotonic())):
                    data = os.read(vm.stdout.fileno(), 8192)
                    if not data:
                        break
                    text = (text + data)[-65536:]
                    if b'probe of fec00000.v3d failed' in text:
                        self.fail(text[-600:])
                    if not sent and b'[root@BATOCERA ~]#' in text:
                        vm.stdin.write(b'test -c /dev/dri/renderD128 && '
                                       b'readlink /sys/class/drm/renderD128/device/driver '
                                       b'| grep -q /v3d$; printf "probe:%s:%d\\n" v3d $?\r')
                        vm.stdin.flush()
                        sent = True
                    if b'probe:v3d:0' in text:
                        return
                    if b'probe:v3d:1' in text:
                        break
                self.fail(text[-850:])
            finally:
                vm.kill()

    def run_qtest(self, check, trace=None, accel='qtest'):
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
                '-display', 'none', '-serial', 'none', '-monitor', 'none',
                '-accel', accel, '-qtest', 'stdio', '-qtest-log', '/dev/null',
                *self.extra]
        if trace:
            args.extend(['-d', 'trace:bcm2711_v3d_*',
                         '-D', trace])
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as vm:
            def qt(line):
                vm.stdin.write(line + '\n')
                vm.stdin.flush()
                reply = vm.stdout.readline().split()
                self.assertEqual(reply[:1], ['OK'], line)
                if len(reply) > 1:
                    return int(reply[1], 0)

            def read(base, offset):
                return qt(f'readl {base + offset:#x}')

            def write(base, offset, value):
                qt(f'writel {base + offset:#x} {value:#x}')

            def asserted():
                # VPU raw interrupt register, VC source 10 = SPI 74.
                return bool(read(0xfe002000, 8) & (1 << 10))

            try:
                write(0xfe100000, 0x10c, 0x5a000040)  # PM_GRAFX.V3DRSTN
                check(qt, read, write, asserted)
            finally:
                vm.kill()

    def test_ident_and_irq(self):
        def check(qt, read, write, asserted):
            # Linux's revision fields and Mesa's QPU count calculation.
            ident = read(HUB, 0x0c)
            self.assertEqual(ident & 0xfff, 0x124)
            self.assertEqual(read(HUB, 0x14), 0xe00)
            self.assertEqual(read(CORE, 0) >> 24, 4)
            info = read(CORE, 4)
            self.assertEqual(info & 15, 2)
            self.assertEqual(((info >> 4) & 15) * ((info >> 8) & 15), 8)
            write(HUB, 0x0c, 0)
            self.assertEqual(read(HUB, 0x0c), ident)
            for bank in (HUB, CORE):
                write(bank, 0x54, 2)
                self.assertEqual(read(bank, 0x50), 2)
            self.assertFalse(asserted())
            write(CORE, 0x64, 2)
            self.assertTrue(asserted())
            write(HUB, 0x64, 2)
            write(CORE, 0x58, 2)
            self.assertTrue(asserted())
            write(HUB, 0x60, 2)
            self.assertFalse(asserted())
            self.assertEqual(read(HUB, 0x50), 2)
            write(HUB, 0x58, 2)
            self.assertEqual(read(HUB, 0x50), 0)

        self.run_qtest(check)

    def test_grafx_reset(self):
        def check(qt, read, write, asserted):
            write(0xfe700000, 0x34, 0x20)  # DSI1 interrupt mask
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            write(CORE, 0x160, 0x1000)
            write(CORE, 0x168, 0x1004)
            qt('clock_step 10000')
            self.assertEqual(read(HUB, 0x1234), 0x1000)
            self.assertTrue(asserted())
            write(CORE, 0x164, 0x3000)
            write(CORE, 0x16c, 0x3004)
            write(0xfe100000, 0x10c, 0x5a000000)
            self.assertFalse(asserted())
            write(CORE, 0x54, 2)  # held in reset
            write(0xfe100000, 0x10c, 0x5a000040)
            qt('clock_step 10000')
            for reg in (0x50, 0x1200, 0x1204, 0x1234):
                self.assertEqual(read(HUB, reg), 0)
            for reg in (0x50, 0x110, 0x114, 0x160, 0x164):
                self.assertEqual(read(CORE, reg), 0)
            self.assertEqual(read(0xfe700000, 0x34), 0x20)
            write(CORE, 0x54, 2)
            self.assertEqual(read(CORE, 0x50), 2)

        self.run_qtest(check)

    def test_query_prefix(self):
        def check(qt, read, write, asserted):
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            write(0x100000, 4, 0x30000200)
            # Empty VCD cache, counter address straddling a page, disable, HALT.
            qt('write 0x200ffc 4 0x135c0010')
            write(CORE, 0x160, 0x1ffc)
            write(CORE, 0x168, 0x2008)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x1ffd)
            self.assertEqual(read(HUB, 0x1234), 0x2000)
            self.assertTrue(asserted())
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 8, 0x30000400)
            qt('write 0x400000 8 0x32005c0000000000')
            write(CORE, 0x168, 0x2001)  # last operand byte beyond CT0EA
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x1ffd)
            self.assertFalse(asserted())
            write(CORE, 0x168, 0x2008)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x2007)
            self.assertFalse(asserted())
            self.assertEqual(read(CORE, 0x50), 0)

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'query.trace'
            self.run_qtest(check, trace)
            addresses = [line.split()[-1] for line in trace.read_text().splitlines()
                         if 'v3d_query' in line]
            self.assertEqual(addresses, ['0x00321000', '0x00000000'])

    def test_tile_buffers(self):
        def check(qt, read, write, asserted):
            write(CORE, 0x170, 0x410000)  # CT0QMA
            write(CORE, 0x174, 0x80000)   # CT0QMS
            write(CORE, 0x15c, 0x500002)  # CT0QTS, enabled
            write(CORE, 0x160, 0x1000)
            write(CORE, 0x168, 0x1004)
            write(CORE, 0x170, 0x610000)
            write(CORE, 0x174, 0x10000)
            write(CORE, 0x16c, 0x2004)  # CT1 must not latch CT0 state
            self.assertEqual(read(CORE, 0x300), 0x410000)
            self.assertEqual(read(CORE, 0x304), 0x80000)
            self.assertEqual(read(CORE, 0x15c), 0x500002)
            write(0xfe100000, 0x10c, 0x5a000000)
            for reg in (0x15c, 0x170, 0x174, 0x300, 0x304):
                self.assertEqual(read(CORE, reg), 0)

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'pool.trace'
            self.run_qtest(check, trace)
            self.assertIn('pool 0x00410000 size 0x00080000 state 0x00500000',
                          trace.read_text())

    def test_gl_shader_state(self):
        def check(qt, read, write, asserted):
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            write(0x100000, 4, 0x30000200)
            write(0x100000, 8, 0x30000300)
            # 36-byte record at GPU 0x2fe0 and one 16-byte attribute.
            qt('write 0x200000 6 0x40e12f000000')
            write(0x300fe0, 12, 0x510003)
            write(0x300fe0, 20, 0x520003)
            write(0x300fe0, 28, 0x530003)
            write(CORE, 0x160, 0x1000)
            write(CORE, 0x168, 0x1006)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x1000)
            self.assertEqual(read(HUB, 0x1234), 0x3000)
            self.assertTrue(asserted())
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 12, 0x30000500)
            write(0x500000, 0, 0x540000)
            write(CORE, 0x168, 0x1006)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x1005)
            self.assertFalse(asserted())

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'shader.trace'
            self.run_qtest(check, trace)
            lines = [line for line in trace.read_text().splitlines() if 'v3d_shader' in line]
            self.assertEqual(len(lines), 1)
            self.assertIn('attrs 1 cs 0x00530000 vs 0x00520000 fs 0x00510000', lines[0])

    def test_coordinate_shader(self):
        # Mesa 23.2.1 V3D 4.2: clip.xy = 2 * position.xy - 1, z = w = 1.
        # VPM rows 4 and 5 contain viewport-relative 24.8 coordinates.
        code = struct.pack('<27Q',
                           0x3de02183bc807001, 0x3c403186bb800000, 0x3de02184bc807000,
                           0x559030c6bbb80100, 0x55907086bb1800c0, 0x3c40318105811000,
                           0x55913086bbb80100, 0x55903106bb9800c0, 0x3c40318405820000,
                           0x558170c005b99100, 0x558191c405fa20c5, 0x3de02180f8807000,
                           0x3d9061880583e187, 0x5440300105233200, 0x55e020c0f8b27001,
                           0x3c403182f6800000, 0x3de02180f880f002, 0x3c003180f6803000,
                           0x3c003184f583a000, 0x3de02180f882f003, 0x3c003181f5838000,
                           0x3de02180f8827004, 0x3de02180f880f005, 0x3c003186bb816000,
                           0x3c203186bb800000, 0x3c003186bb800000, 0x3c003186bb800000,
                           )
        uniforms = struct.pack('<14f', 2, 0, -1, 0, 2, -1, 0, 0, 1, 2560, 5120, 1, 0, 0)
        record = struct.pack('<9I', 0x40002, 0x01010101, 0, 0, 0, 0, 0, 0x4007, 0x5000)
        attr = struct.pack('<4I', 0x3000, 0x220a, 8, 3)
        vertices = struct.pack('<8f', 99, 99, 0, 0, 1, 0.5, 0.25, 1)
        cmd = bytes.fromhex('7800000000cf02cf02 06 6b00000000d002d002 60037000 '
                            '6c000a000000140000 4001200000 24040300000001000000 04')

        def check(qt, read, write, asserted):
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            for page, data in enumerate([cmd, record + attr, vertices, code, uniforms], 1):
                dest = 0x200000 + page * 0x2000
                qt(f'write {dest:#x} {len(data)} 0x{data.hex()}')
                if page != 4:
                    write(0x100000, page * 4, 0x30000000 | (dest >> 12))
            write(CORE, 0x15c, 0x600002)
            write(CORE, 0x170, 0x560000)
            write(CORE, 0x174, 0x85000)
            write(CORE, 0x160, 0x1000)
            write(CORE, 0x168, 0x1000 + len(cmd))
            qt('clock_step 10000')
            self.assertEqual(read(HUB, 0x1234), 0x4000)
            self.assertEqual(read(HUB, 0x122c), 0)  # L2T
            self.assertTrue(asserted())
            self.assertEqual(read(CORE, 0x110), 0x1000 + len(cmd) - 11)
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 16, 0x30000208)
            # The first uniform spans discontiguous GPU pages. A fault on
            # the continuation is attributed to L2T, not the command reader.
            write(0x204000, 32, 0x5ffe)
            qt(f'write 0x20affe 2 0x{uniforms[:2].hex()}')
            write(CORE, 0x168, 0x1000 + len(cmd))
            qt('clock_step 10000')
            self.assertEqual(read(HUB, 0x1234), 0x6000)
            self.assertEqual(read(HUB, 0x122c), 0)
            self.assertTrue(asserted())
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 24, 0x30000220)
            qt(f'write 0x220000 {len(uniforms) - 2} 0x{uniforms[2:].hex()}')
            write(CORE, 0x168, 0x1000 + len(cmd))
            qt('clock_step 10000')
            # A missing PTB page cannot complete binning.
            self.assertEqual(read(CORE, 0x110), 0x1000 + len(cmd) - 1)
            self.assertEqual(read(HUB, 0x1234), 0x560000)
            self.assertEqual(read(HUB, 0x122c), 1 << 5)
            self.assertEqual(read(CORE, 0x50), 0)
            self.assertTrue(asserted())
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, 0xd0401 | 1 << 20)
            write(HUB, 0x64, 0x20)
            write(CORE, 0x64, 2)
            # Three discontiguous pages. The middle page is read-only.
            write(0x100000, 0x560 * 4, 0x30000300)
            write(0x100000, 0x561 * 4, 0x10000400)
            write(0x100000, 0x562 * 4, 0x30000500)
            write(0x400000, 0, 0x12345678)
            write(CORE, 0x168, 0x1000 + len(cmd))
            qt('clock_step 10000')
            self.assertEqual(read(HUB, 0x1234), 0x561000)
            self.assertEqual(read(HUB, 0x50), 0x20)
            self.assertTrue(read(HUB, 0x1200) & (1 << 12))
            self.assertEqual(read(0x400000, 0), 0x12345678)
            self.assertEqual(read(CORE, 0x134), 0)
            self.assertEqual(read(CORE, 0x50), 0)
            write(HUB, 0x58, 0x20)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 0x561 * 4, 0x30000400)
            write(CORE, 0x168, 0x1000 + len(cmd))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x1000 + len(cmd))
            self.assertEqual(read(CORE, 0x134), 1)
            self.assertEqual(read(CORE, 0x50), 2)
            self.assertTrue(asserted())
            # Only the bottom-left tile overlaps this 20x40 triangle.
            self.assertEqual(qt('readb 0x300000'), 107)
            # Colour masks at their default (0) are left out of the list.
            self.assertEqual(qt('readb 0x300020'), 36)
            self.assertEqual(qt('readb 0x30002a'), 18)
            for addr in (0x300040, 0x400000, 0x5003c0):
                self.assertEqual(qt(f'readb {addr:#x}'), 18)
            write(CORE, 0x58, 2)
            self.assertFalse(asserted())

            # The tile state array holds 256 bytes per tile on V3D 4.2.
            for page in range(9):
                write(0x100000, (0x600 + page) * 4, 0x30000900 + page)
            # A second draw requires another state snapshot for touched tiles.
            for page, phys in [(0x565, 0x600), (0x566, 0x700), (0x567, 0x800)]:
                write(0x100000, page * 4, 0x30000000 | phys)
            multi = cmd[:-1] + cmd[-11:]
            qt(f'write 0x202000 {len(multi)} 0x{multi.hex()}')
            write(CORE, 0x168, 0x1000 + len(multi))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x134), 2)
            self.assertEqual(qt('readb 0x30002a'), 16)
            self.assertEqual(qt('readl 0x30002b'), 0x565000)
            self.assertEqual(qt('readb 0x600000'), 107)
            self.assertEqual(qt('readb 0x60002a'), 18)
            self.assertEqual(read(CORE, 0x300), 0x565040)
            self.assertEqual(read(0x900000, 0), 0x56002a)
            self.assertEqual(qt('readb 0x300040'), 18)

            # An index offset is in bytes, even for 16- and 32-bit elements.
            for bits, fmt in enumerate(('B', 'H', 'I')):
                indices = struct.pack('<3' + fmt, 3, 1, 2)
                qt(f'write 0x206080 {len(indices)} 0x{indices.hex()}')
                setup = bytes([44]) + struct.pack('<II', 0x3000, 128 + len(indices))
                draw = bytes([32, 4 | (bits << 6)]) + struct.pack('<II', 3, 128)
                data = cmd[:-11] + setup + draw + bytes([4])
                qt(f'write 0x202000 {len(data)} 0x{data.hex()}')
                write(CORE, 0x168, 0x1000 + len(data))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x134), 3 + bits)
                self.assertEqual(qt('readb 0x300020'), 32)
                self.assertEqual(qt('readb 0x300021'), 4 | (bits << 6))
                self.assertEqual(qt('readl 0x300026'), 0x3080)
                write(CORE, 0x58, 2)
                qt(f'writeb {0x202000 + len(cmd) - 6:#x} {127 + len(indices)}')
                write(CORE, 0x168, 0x1000 + len(data))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x110), 0x1000 + len(data) - 11)
                self.assertFalse(asserted())

            # The last triangle of a 144-vertex strip uses vertices from
            # the ninth SIMD batch. Leading vertices coincide at the origin.
            strip = bytes(142 * 8) + struct.pack('<4f', 1, 0, 0, 1)
            qt(f'write 0x206000 {len(strip)} 0x{strip.hex()}')
            write(0x204000, 48, 143)
            data = cmd[:-11] + bytes.fromhex('24059000000000000000 04')
            qt(f'write 0x202000 {len(data)} 0x{data.hex()}')
            write(CORE, 0x168, 0x1000 + len(data))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x134), 6)
            self.assertEqual(qt('readb 0x300021'), 5)
            self.assertEqual(qt('readl 0x300022'), 4)
            self.assertEqual(qt('readl 0x300026'), 140)

            # A vertex outside the X clip plane is not clipped: within the
            # guard band the clip window bounds the pixels, whether or not
            # it lies inside the viewport.
            write(0x206000, 142 * 8, 0x3fc00000)
            setup = bytes([110]) + struct.pack('<ff', 2560, 5120)
            for width, frames in [(21, 7), (20, 8)]:
                bounded = bytearray(data[:-11] + setup + data[-11:])
                struct.pack_into('<HH', bounded, 15, width, 40)
                qt(f'write 0x202000 {len(bounded)} 0x{bounded.hex()}')
                write(CORE, 0x168, 0x1000 + len(bounded))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x134), frames)

            # Fan centre is vertex zero even across a SIMD batch boundary.
            fan = bytes(142 * 8) + struct.pack('<4f', 1, 0, 0, 1)
            qt(f'write 0x206000 {len(fan)} 0x{fan.hex()}')
            data = cmd[:-11] + bytes.fromhex('24069000000000000000 04')
            qt(f'write 0x202000 {len(data)} 0x{data.hex()}')
            write(CORE, 0x168, 0x1000 + len(data))
            qt('clock_step 10000')
            self.assertEqual(qt('readb 0x300021'), 6)
            self.assertEqual(qt('readl 0x300022'), 144)
            self.assertEqual(qt('readl 0x300026'), 0)

            # Retain vertices 254 and 255 when the strip continues in
            # another tile block. Only triangle 254 has nonzero area.
            long_strip = bytes(255 * 8) + struct.pack('<2f', 1, 0) + struct.pack('<2f', 0, 1) * 8
            qt(f'write 0x206000 {len(long_strip)} 0x{long_strip.hex()}')
            write(0x204000, 48, 263)
            data = cmd[:-11] + bytes.fromhex('24050801000000000000 04')
            qt(f'write 0x202000 {len(data)} 0x{data.hex()}')
            write(CORE, 0x168, 0x1000 + len(data))
            qt('clock_step 100000')
            self.assertEqual(read(CORE, 0x110), 0x1000 + len(data))
            self.assertEqual(qt('readb 0x300000'), 16)
            self.assertEqual(qt('readb 0x600021'), 5)
            self.assertEqual(qt('readl 0x600026'), 254)

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'coords.trace'
            self.run_qtest(check, trace)
            log = trace.read_text()
            self.assertIn('steps 27 stop 2 failed 0', log)
            self.assertIn('screen fffff600 ffffec00', log)
            self.assertIn('screen 00000a00 00000000', log)
            self.assertIn('screen fffffb00 00001400', log)

    @staticmethod
    def render_setup():
        # RGBA8, 12x12 tiles, two initial clear passes, generic tile list.
        return bytes.fromhex(
            '7900d002d002400000 790300000000000000 798100000000000000 '
            '790200000000000000 7e04 7b00005600 7a00000c0c0cc00000 '
            '7c000000 1a 1d080000000000000000000000 1903 1b '
            '7c000000 1a 1d080000000000000000000000 1b 13 14b4006200d0006200')

    def test_render_triangles(self):
        # Mesa solid colour FS followed by the matching XY transform VS.
        shaders = struct.pack(
            '<35Q',
            0x3da0f186bb800000, 0x3da13186bb800000, 0x3d817186bb800000,
            0x3d81b1873583e0c4, 0x3c2031873583e146, 0x3c003186bb800000,
            0x3c003186bb800000, 0x3de02183bc807001, 0x3c403186bb800000,
            0x3de02184bc807000, 0x559030c6bbb80100, 0x55907086bb1800c0,
            0x3c40318105811000, 0x55911146bbb80100, 0x55903106bb9800c0,
            0x3d90b18405820000, 0x3c40318005819000, 0x5590700405434140,
            0x5590f046bb380100, 0x5581b0c6bb7800c0, 0x544030c205b33180,
            0x3c003184f6800000, 0x3c00318005811000, 0x54003102f5a3c000,
            0x3d90f181f6803000, 0x3de02180f8817000, 0x3c403180f5839000,
            0x3c00318105823000, 0x3de02180f8807001, 0x3de02180f880f002,
            0x3de02180f882f003, 0x3c003186bb816000, 0x3c203186bb800000,
            0x3c003186bb800000, 0x3c003186bb800000,
        )
        vertex_uniforms = struct.pack('<14f', 2, 0, -1, 0, 2, -1, 92160, 92160,
                                      0, 0, 1, 0.5, 0.5, 1)
        record = struct.pack('<9I', 0x40002, 0x01010101, 0, 0x20665, 0x620000,
                             0x2069f, 0x620010, 0, 0)
        attr = struct.pack('<4I', 0x440000, 0x220a, 8, 5)
        vertices = struct.pack('<12f', 0, 0, 1, 0, 0, 1, 1, 0, 1, 1, 0, 1)
        generic = bytes.fromhex('7d1a3802360000000015001d00b01100b40000000000240019031b12')
        state = bytes.fromhex('6b00000000d002d002 6c0068010000680100 60037000 '
                              '5b0f00803f 5700000000 4081006200')
        tri = bytes.fromhex('24040300000000000000')
        rcl = self.render_setup() + bytes.fromhex('170000 170b0b 0d')

        def check(qt, read, write, asserted):
            def put(addr, data):
                qt(f'write {addr:#x} {len(data)} 0x{data.hex()}')

            put(0x20660, shaders)
            put(0x440000, vertices)
            put(0x620010, vertex_uniforms)
            put(0x620080, record + attr)
            put(0x6200b4, generic)
            put(0x560000, bytes([16]) + struct.pack('<I', 0x565000))
            put(0x565000, state + tri + bytes([18]))
            # The last corner belongs to the second triangle in a strip.
            put(0x440018, struct.pack('<2f', 1, 1))
            put(0x560000 + 143 * 64, state + bytes.fromhex('24050400000000000000 12'))
            put(0x640000, rcl)
            write(CORE, 0x64, 1)
            write(CORE, 0x164, 0x640000)
            for n, (red, expected) in enumerate([(1.0, 0xffff8040), (0.0, 0xff008040)], 1):
                put(0x620000, struct.pack('<4f', red, 0.5, 0.25, 1.0))
                write(CORE, 0x16c, 0x640000 + len(rcl))
                qt('clock_step 1')
                self.assertFalse(asserted())
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x114), 0x640000 + len(rcl))
                self.assertEqual(read(CORE, 0x138), n)
                self.assertEqual(read(CORE, 0x50), 1)
                self.assertTrue(asserted())
                for x, y in [(0, 0), (63, 63), (704, 704), (719, 719)]:
                    self.assertEqual(read(0x240000, (y * 720 + x) * 4), expected)
                for pixel in (64, 704 * 720 + 703, 720 * 720):
                    self.assertEqual(read(0x240000, pixel * 4), 0)
                write(CORE, 0x58, 1)
            put(0x450080, struct.pack('<3H', 2, 0, 1))
            put(0x565000, state + bytes.fromhex('20440300000080004500 12'))
            put(0x620000, struct.pack('<4f', 1, 0, 0, 1))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 0), 0xffff0000)
            self.assertEqual(read(CORE, 0x138), 3)
            write(CORE, 0x58, 1)
            # Premultiplied red at half alpha over opaque blue.
            blended = state[:18] + bytes.fromhex('60037008 530f 541007710f') + state[22:]
            put(0x565000, blended + tri + bytes([18]))
            put(0x620000, struct.pack('<4f', 0.5, 0, 0, 0.5))
            put(0x640000 + 11, struct.pack('<I', 0xffff0000))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 0), 0xff80007f)
            self.assertEqual(read(CORE, 0x138), 4)
            write(CORE, 0x58, 1)
            # Straight alpha multiplies both source colour and source alpha.
            straight = blended.replace(bytes.fromhex('60037008'), bytes.fromhex('6007700a'))
            straight = straight.replace(bytes.fromhex('541007710f'), bytes.fromhex('546007760f'))
            put(0x565000, straight + tri + bytes([18]))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 0), 0xbf40007f)
            self.assertEqual(read(CORE, 0x138), 5)
            write(CORE, 0x58, 1)
            # Colour MAX(ONE, ONE), alpha ADD(ONE, ONE) saturating.
            maxed = blended.replace(bytes.fromhex('541007710f'), bytes.fromhex('541041110f'))
            put(0x565000, maxed + tri + bytes([18]))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 0), 0xff8000ff)
            write(CORE, 0x58, 1)
            # First draw writes stencil 1 over a 32-pixel scissor with
            # colour masked. The next draw passes only where stencil == 1.
            mask = (bytes.fromhex('6b0000000020004000') + state[9:18] +
                    bytes.fromhex('60037004 5001ff4f34ff 57ffff0000') + state[-5:])
            test = state[:18] + bytes.fromhex('60037004 5001ff4a32ff') + state[22:]
            put(0x565000, mask + tri + bytes([16]) + struct.pack('<I', 0x567000))
            put(0x567000, test + tri + bytes([18]))
            put(0x620000, struct.pack('<4f', 1, 0, 0, 1))
            put(0x640000 + 11, bytes(4))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 7)
            self.assertEqual(read(0x240000, 31 * 4), 0xffff0000)
            self.assertEqual(read(0x240000, 32 * 4), 0)
            write(CORE, 0x58, 1)
            # Configuration bits 0 and 1 draw forward- and reverse-facing
            # triangles; bit 2 swaps which winding is forward-facing.
            drawn = {}
            for frame, faces in enumerate([1, 2, 5, 6, 0], 8):
                culled = state.replace(bytes.fromhex('60037000'),
                                       bytes([0x60, faces, 0x70, 0]))
                put(0x565000, culled + tri + bytes([18]))
                write(CORE, 0x16c, 0x640000 + len(rcl))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x138), frame)
                drawn[faces] = read(0x240000, 0) == 0xffff0000
                write(CORE, 0x58, 1)
            self.assertNotEqual(drawn[1], drawn[2])
            self.assertEqual(drawn[1], drawn[6])
            self.assertEqual(drawn[2], drawn[5])
            self.assertFalse(drawn[0])
            # A point of size 4 on vertex 0, the top-left corner, covers
            # the pixels whose centres are within 2 of it.
            size = bytes([104]) + struct.pack('<f', 4.0)
            put(0x565000, state + size + bytes.fromhex('24000100000000000000 12'))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 13)
            self.assertEqual([read(0x240000, (y * 720 + x) * 4)
                              for x, y in [(0, 0), (1, 1), (2, 0), (0, 2)]],
                             [0xffff0000, 0xffff0000, 0, 0])
            write(CORE, 0x58, 1)
            # A line of width 2 from vertex 0 to vertex 1 along the top
            # edge covers the pixel centres within 1 of it: row 0 only.
            width = bytes([105]) + struct.pack('<f', 2.0)
            put(0x565000, state + width + bytes.fromhex('24010200000000000000 12'))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 14)
            self.assertEqual([read(0x240000, (y * 720 + x) * 4)
                              for x, y in [(0, 0), (40, 0), (3, 1)]],
                             [0xffff0000, 0xffff0000, 0])
            write(CORE, 0x58, 1)
            put(0x565000, state + tri + bytes([18]))
            # Unsupported fragment instructions cannot retire the job.
            put(0x20660, bytes(8))
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x114), 0x640066)
            self.assertFalse(asserted())

        self.run_qtest(check)

    def test_depth_only_clear(self):
        # Invariant Z writes with all colour channels masked preserve the
        # RCL clear colour, even if both indexed triangles cover the tile.
        code = struct.pack(
            '<25Q',
            0x3c203186bb800000, 0x3c203186bb800000, 0x3c003186bb800000,
            0x3c203206bbf80140, 0x3c003186bb800000, 0x3c003186bb800000,
            0x3de02183bc807000, 0x3de02184bc807003, 0x3c402186ba82e100,
            0x55e02045bcb870c1, 0x559030c6bbc40180, 0x55e02087bc187142,
            0x54403100f6c83180, 0x54403043f5bb81c0, 0x54003102f6c44180,
            0x3de02180f881f000, 0x3c003180f583a000, 0x3c0031810582c000,
            0x3de02180f8807001, 0x3de02180f880f002, 0x3de02180f8837183,
            0x3c003186bb816000, 0x3c203186bb800000, 0x3c003186bb800000,
            0x3c003186bb800000,
        )
        record = struct.pack('<9I', 0x40302, 0x01010101, 0, 0xd00565, 0x1560000,
                             0xd00597, 0x1560004, 0, 0)
        attr = struct.pack('<4I', 0x1460000, 0x4408, 32, 3)
        vertices = b''.join(struct.pack('<4f16x', x, y, 1, 1)
                            for x, y in [(-1, -1), (1, -1), (1, 1), (-1, 1)])
        state = bytes.fromhex('6b00000000d002d002 6c0068010000680100 6003f000 5b0f00803f '
                              '57ffff0000 4021005601 20040600000080004601 12')
        generic = bytes.fromhex('7d1a3802360000000015001d40b011a0050000000000160119011b12')
        rcl = bytearray(self.render_setup())
        struct.pack_into('<I', rcl, 11, 0xff332211)
        rcl += bytes.fromhex('170000 0d')

        def check(qt, read, write, asserted):
            def put(addr, data):
                qt(f'write {addr:#x} {len(data)} 0x{data.hex()}')

            put(0xd00560, code)
            put(0x1460000, vertices + bytes([0, 1, 2, 2, 3, 0]))
            put(0x1560000, struct.pack('<I4f', 0xffffff84, 92160, 92160, 1, 0))
            put(0x1560020, record + attr)
            put(0x560000, state)
            put(0x6200b4, generic)
            put(0x640000, rcl)
            write(CORE, 0x164, 0x640000)
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 1)
            self.assertEqual(read(0x1160000, 0), 0xff112233)
            # Per-pixel Z (gl_FragDepth) renders too, colour still masked.
            write(0x1560000, 0, 0xffffff8c)
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 2)
            self.assertEqual(read(0x1160000, 0), 0xff112233)
            # Another Z specifier is not silently taken for either.
            write(0x1560000, 0, 0xffffff88)
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 2)

        self.run_qtest(check)

    def test_vertex_color_strip(self):
        # EmulationStation's XY and normalized RGBA attributes, four varyings.
        shaders = struct.pack(
            '<52Q',
            0x3d103186bb800000, 0x5510b046bbc00000, 0x551120c305ca9000,
            0x5530600405d2b000, 0x5420208505c68000, 0x3c0021860582a000,
            0x3c2031873583e0c4, 0x3c0031873583e146, 0x3c003186bb800000,
            0x3c403186bb800000, 0x3d903186bb800000, 0x3de02183bc807000,
            0x55817086bbd400c0, 0x55905186bbc000c0, 0x544030c6bbc400c0,
            0x3d913186bb800000, 0x3de02184bc807001, 0x5581f046bbd40100,
            0x3d903186bb800000, 0x54403006bbc00100, 0x3d8231820582a000,
            0x3d82718105811000, 0x3d82b186bb800000, 0x3c40318305833280,
            0x5583f0c205d18100, 0x54402050baa6a000, 0x3de0218bbc807002,
            0x3c0031800583e188, 0x3de0218cbc807003, 0x5400310205dd80c5,
            0x55e0200dbcc47404, 0x540030c6bbf801c4, 0x5400304405eb424f,
            0x3de0218ebc807005, 0x5400310205c63400, 0x3de02180f88372c4,
            0x54403003f6a80000, 0x3de02180f8837305, 0x3de02180f8837346,
            0x3c003182f6804000, 0x540030c1f5c3b400, 0x3de02180f8837387,
            0x3c003184f583a000, 0x3de02180f880f000, 0x3c0031800582b000,
            0x3de02180f8827001, 0x3de02180f8807002, 0x3de02180f8837403,
            0x3c003186bb816000, 0x3c203186bb800000, 0x3c003186bb800000,
            0x3c003186bb800000,
        )
        record = struct.pack('<9I', 0x04041002, 0x01010101, 0, 0xd007d5, 0x1580064,
                             0xd0081f, 0x1580064, 0, 0)
        attrs = struct.pack('<8I', 0x19a0000, 0x220a, 40, 3, 0x19a0010, 0x4050, 40, 3)
        vertices = b''.join(struct.pack('<2f8x4B20x', x, y, 64, 128, 192, 255)
                            for x, y in [(0, 0), (0, 576), (640, 0), (640, 576)])
        uniforms = struct.pack('<16f', 2/640, 0, 0, 0, 0, -2/576, 0, 0,
                               -1, 1, 0, 1, 81920, -73728, 0.5, 0.5)
        state = bytes.fromhex('6b2500360080024002 6c0065010000560100 60077008 5b0f00803f '
                              '5700000000 530f 546007760f 40e2005801 24050400000000000000 12')
        generic = bytes.fromhex('7d1a3802360000000015001d00b01100b40000000000240019031b12')
        rcl = self.render_setup() + bytes.fromhex('170000 0d')

        def check(qt, read, write, asserted):
            for addr, data in [(0xd007d0, shaders), (0x15800e0, record + attrs),
                               (0x1580064, uniforms), (0x19a0000, vertices),
                               (0x560000, state), (0x6200b4, generic), (0x640000, rcl)]:
                qt(f'write {addr:#x} {len(data)} 0x{data.hex()}')
            write(CORE, 0x164, 0x640000)
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 1)
            for x, y in [(37, 54), (63, 63)]:
                self.assertEqual(read(0x240000, y * 2880 + x * 4), 0xff4080c0)
            for x, y in [(36, 54), (37, 53)]:
                self.assertEqual(read(0x240000, y * 2880 + x * 4), 0)

        self.run_qtest(check)

    def test_texture_sampler(self):
        # Mesa 4.2 normalized sampler2D shader: two smooth varyings, two
        # WRtmuc parameters, two packed f16 reads and a uniform opacity.
        shaders = struct.pack(
            '<49Q',
            0x3e903186bb800000, 0x5690f046bbc00000, 0x5400310205ce9000,
            0x3c2031800582c000, 0x3c203886bbe00000, 0x3c003846bbe80000,
            0x3cd07186bb800000, 0x649090c6bba40000, 0x74001106bba40000,
            0x6400114735abe0c4, 0x74001186bba80000, 0x3c2031873583e146,
            0x3c003186bb800000, 0x3c003186bb800000, 0x3de02183bc807001,
            0x3c403186bb800000, 0x3de02184bc807000, 0x559030c6bbb80100,
            0x55907086bb1800c0, 0x3c40318105811000, 0x5591124105b99100,
            0x55903106bb9800c0, 0x3d81718405820000, 0x55819286bbf80105,
            0x5581d206bbf800c6, 0x3d90b18405834240, 0x544030400547e1c8,
            0x5582f0c005bb810a, 0x55831346bbf800cb, 0x3c4021920583e30d,
            0x3d83b18305833480, 0x55e02100f8a27004, 0x5583f080f6f8110e,
            0x55841446bbf800cf, 0x3de02180f881f005, 0x3c4021930583e411,
            0x3c003183f5838000, 0x3c003181058324c0, 0x55913002f6a44000,
            0x3de02180f881f000, 0x3c403181f583a000, 0x3c00318205820000,
            0x3de02180f880f001, 0x3de02180f8817002, 0x3de02180f882f003,
            0x3c003186bb816000, 0x3c203186bb800000, 0x3c003186bb800000,
            0x3c003186bb800000,
        )
        record = struct.pack('<9I', 0x02041002, 0x01010101, 0, 0x2086d, 0x6200b4,
                             0x208df, 0x6200c0, 0, 0)
        attr = struct.pack('<4I', 0x440000, 0x220a, 8, 5)
        vertices = struct.pack('<12f', 0, 0, 1, 0, 0, 1, 1, 0, 1, 1, 0, 1)
        uniforms = struct.pack('<20f', 2, 0, -1, 1, 0, 0, 0, 2, -1, 92160, 0, 1,
                               0, 92160, 0, 0, 1, 0.5, 0.5, 1)
        # 720x720 UIF, BGRA swizzle, clamp to edge, nearest min/mag.
        desc = bytes.fromhex('0000a600 60810040 0bd04200 40c8a900 40000000 00000000')
        state = bytes.fromhex('6b00000000d002d002 6c0068010000680100 60037008 5b0f00803f '
                              '5700000000 530f 541007710f 4041016200 24040600000000000000 12')
        generic = bytes.fromhex('7d1a3802360000000015001d00b01100b40000000000240019031b12')
        rcl = self.render_setup()[:-8] + struct.pack('<II', 0x620200, 0x62021c)
        rcl += bytes.fromhex('170000 0d')

        def check(qt, read, write, asserted):
            def put(addr, data):
                qt(f'write {addr:#x} {len(data)} 0x{data.hex()}')

            put(0x20850, bytes.fromhex('0700100000000900'))
            put(0x20868, shaders)
            put(0x440000, vertices)
            put(0x560000, state)
            put(0x6200b4, struct.pack('<IIf', 0x640003, 0x20850, 1.0))
            put(0x6200c0, uniforms)
            put(0x620140, record + attr)
            put(0x620200, generic)
            put(0x640000, desc)
            put(0x760000, rcl)
            # Horizontal and vertical neighbours on different utiles.
            for offset, color in [(0, 0xff102030), (64, 0xff00ff00), (128, 0xffff0000)]:
                write(0xa60000, offset, color)
            write(CORE, 0x164, 0x760000)
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 1)
            self.assertEqual(read(0x240000, 0), 0xff102030)
            self.assertEqual(read(0x240000, 16), 0xff00ff00)
            self.assertEqual(read(0x240000, 4 * 2880), 0xffff0000)
            self.assertEqual(read(0x240000, 4), 0)

            # A half-resolution RG8 atlas returns R as luminance, G as
            # alpha. Pixel (1,1) samples a quarter texel along both axes.
            atlas = (0xa60000 | (360 << 58) | (360 << 72) | (1 << 86) |
                     (2 << 100) | (2 << 108) | (2 << 111) | (2 << 114) |
                     (3 << 117) | (1 << 134))
            put(0x640000, atlas.to_bytes(24, 'little'))
            put(0x20850, bytes.fromhex('0400100000000900'))
            put(0xa60000, bytes.fromhex('00ff ffff'))
            put(0xa60010, bytes.fromhex('00ff 00ff'))
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 2)
            self.assertEqual(read(0x240000, 0), 0xff000000)
            self.assertEqual(read(0x240000, 4), 0xff404040)
            self.assertEqual(read(0x240000, 2884), 0xff303030)

            # Nearest for magnification, bilinear for minification. Changing
            # only the image width changes the derivative in texture space.
            put(0x20850, bytes.fromhex('0500100000000900'))
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 4), 0xff000000)
            put(0x640000, (atlas + (720 << 58)).to_bytes(24, 'little'))
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 4)
            self.assertEqual(read(0x240000, 0), 0xff404040)

            # Without the strict UIF bit, narrow level-zero images select
            # linear utiles, one block column, then two block columns.
            put(0x20850, bytes.fromhex('0700100000000900'))
            for width, y, offset in [(2, 4, 64), (8, 8, 256), (16, 8, 512)]:
                image = int.from_bytes(desc, 'little') & ~((1 << 134) | (0x3fff << 58))
                put(0x640000, (image | (width << 58)).to_bytes(24, 'little'))
                write(0xa60000, offset, 0xffabcdef)
                write(CORE, 0x16c, 0x760000 + len(rcl))
                qt('clock_step 10000')
                self.assertEqual(read(0x240000, y * 2880), 0xffabcdef)
                write(0xa60000, offset, 0)

            # 2x2 RGBA8: the first pixel straddles the top and left edges.
            # Red is in the last column, green in the last row.
            image = (0xa60000 | (2 << 58) | (2 << 72) | (1 << 86) |
                     (4 << 100) | (0xa9c << 108))
            put(0x640000, image.to_bytes(24, 'little'))
            put(0xa60000, struct.pack('<2I', 0xff000000, 0xffff0000))
            put(0xa60010, struct.pack('<2I', 0xff00ff00, 0xffffff00))
            # Mirrored repeat (2) reflects: an edge texel is its own
            # neighbour, as in clamp. Bit 3 enables anisotropy.
            for wrap, color in [(9, 0xff000000), (8, 0xff7f0000),
                                (1, 0xff007f00), (0, 0xff7f7f00),
                                (0x0a, 0xff000000), (0x02, 0xff007f00),
                                (0x12, 0xff000000)]:
                put(0x20850, struct.pack('<II', 0x10000c, wrap << 16))
                write(CORE, 0x16c, 0x760000 + len(rcl))
                qt('clock_step 10000')
                self.assertEqual(read(0x240000, 0), color, wrap)

            # Two levels: 16x16 level 0 in two block columns at the base
            # pointer, its 8x8 level 1 in one column 256 bytes below.
            # Unbiased, the quad magnifies level 0; a +8 fixed bias with
            # nearest mip selection reads level 1.
            image = (0xa60000 | (16 << 58) | (16 << 72) | (1 << 86) |
                     (4 << 100) | (2 << 108) | (3 << 111) | (4 << 114) |
                     (5 << 117) | (1 << 120))
            put(0x640000, image.to_bytes(24, 'little'))
            put(0xa60000, struct.pack('<I', 0xff404040) * 256)
            put(0xa5ff00, struct.pack('<I', 0xffc0c0c0) * 64)
            for bias, color in [(0, 0xff404040), (0x800, 0xffc0c0c0)]:
                put(0x20850, struct.pack('<II', 0xf0000007, 9 << 16 | bias))
                write(CORE, 0x16c, 0x760000 + len(rcl))
                qt('clock_step 10000')
                self.assertEqual(read(0x240000, 0), color, bias)

            # A 2x2 R16 unorm image, swizzled R R R 1, in one linear utile.
            image = (0xa60000 | (2 << 58) | (2 << 72) | (1 << 86) |
                     (10 << 100) | (2 << 108) | (2 << 111) | (2 << 114) |
                     (1 << 117))
            put(0x640000, image.to_bytes(24, 'little'))
            put(0x20850, struct.pack('<II', 0x100007, 9 << 16))
            put(0xa60000, struct.pack('<H', 0x8000) + bytes(30))
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 0), 0xff808080)

            # A 2x2 RGBA16F image in one linear utile, bilinear: at the
            # edge the other texels have weight 0, and their NaNs no effect.
            image = (0xa60000 | (2 << 58) | (2 << 72) | (1 << 86) |
                     (18 << 100) | (2 << 108) | (3 << 111) | (4 << 114) |
                     (5 << 117))
            put(0x640000, image.to_bytes(24, 'little'))
            put(0x20850, struct.pack('<II', 0x100004, 9 << 16))
            put(0xa60000, struct.pack('<4e', 1, 0, 1, 1) + b'\xff' * 56)
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            self.assertEqual(read(0x240000, 0), 0xffff00ff)

            # A half-resolution R8 UIF image, swizzled R R R 1: one-byte
            # texels sit in 8x8 utiles, so texel (8,0) is at byte 64 and
            # texel (0,8) at byte 128.
            image = (0xa60000 | (360 << 58) | (360 << 72) | (1 << 86) |
                     (0 << 100) | (2 << 108) | (2 << 111) | (2 << 114) |
                     (1 << 117) | (1 << 134))
            put(0x640000, image.to_bytes(24, 'little'))
            put(0x20850, bytes.fromhex('0700100000000900'))
            put(0xa60000, bytes(256))
            put(0xa60000, bytes([0x80, 0x10]))
            put(0xa60040, bytes([0x40]))
            put(0xa60080, bytes([0x20]))
            write(CORE, 0x16c, 0x760000 + len(rcl))
            qt('clock_step 10000')
            for x, y, color in [(0, 0, 0xff808080), (2, 0, 0xff101010),
                                (16, 0, 0xff404040), (0, 16, 0xff202020)]:
                self.assertEqual(read(0x240000, 4 * x + y * 2880), color,
                                 (x, y))

        self.run_qtest(check)

    def test_uif_tile_transfer(self):
        def check(qt, read, write, asserted):
            # 4x4 pixel utiles, 8x8 pixel blocks, 96 padded block rows.
            samples = [(0, 0, 0), (3, 3, 60), (4, 0, 64), (0, 4, 128),
                       (4, 4, 192), (8, 0, 256), (0, 8, 1024), (32, 0, 98304)]
            for x, y, offset in samples:
                write(0x240000, 2880 * y + 4 * x, 0xff000001 + offset)
            qt('writeb 0x560000 18')
            write(CORE, 0x164, 0x640000)
            for fmt in (4, 5):
                tiled = struct.pack('<QI', (96 << 28) | (27 << 12) | (fmt << 4), 0x300000)
                for src, dst in [(struct.pack('<QI', (2880 << 28) | (27 << 12), 0x240000), tiled),
                                 (tiled, struct.pack('<QI', (2880 << 28) | (27 << 12), 0x480000))]:
                    generic = (bytes([125, 30]) + src + bytes.fromhex('1a3802360000000015001d')
                               + dst + bytes([27, 18]))
                    data = self.render_setup()[:-4] + struct.pack('<I', 0x6200b4 + len(generic))
                    data += bytes.fromhex('170000 0d')
                    qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
                    qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
                    write(CORE, 0x16c, 0x640000 + len(data))
                    qt('clock_step 10000')
                    self.assertEqual(read(CORE, 0x50), 1)
                    write(CORE, 0x58, 1)
                for x, y, offset in samples:
                    dest = offset + (16384 if fmt == 5 and x == 32 else 0)
                    self.assertEqual(read(0x300000, dest), 0xff000001 + offset)
                    self.assertEqual(read(0x480000, y * 2880 + x * 4), 0xff000001 + offset)
                    write(0x480000, y * 2880 + x * 4, 0)

        self.run_qtest(check)

    def test_small_tile_layouts(self):
        def check(qt, read, write, asserted):
            for fmt, width, height, offsets in [
                    (1, 4, 12, [(3, 3, 60), (0, 4, 64), (0, 8, 128)]),
                    (1, 12, 4, [(4, 0, 64), (8, 0, 128)]),
                    (2, 8, 16, [(4, 4, 192), (0, 8, 256)]),
                    (3, 16, 16, [(8, 0, 256), (0, 8, 512), (8, 8, 768)])]:
                generic = (bytes.fromhex('7d1e00b00100b400000000002400 1a3802360000000015001d')
                           + struct.pack('<QI', (27 << 12) | (fmt << 4), 0x300000)
                           + bytes([27, 18]))
                setup = bytearray(self.render_setup())
                struct.pack_into('<HH', setup, 2, width, height)
                struct.pack_into('<Q', setup, 44, 0x100101010000)
                struct.pack_into('<I', setup, len(setup) - 4, 0x6200b4 + len(generic))
                data = setup + bytes.fromhex('170000 0d')
                for x, y, offset in offsets:
                    write(0x240000, y * 2880 + x * 4, 0xff000000 + offset + width)
                qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
                qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
                qt('writeb 0x560000 18')
                write(CORE, 0x164, 0x640000)
                write(CORE, 0x16c, 0x640000 + len(data))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x50), 1)
                write(CORE, 0x58, 1)
                for x, y, offset in offsets:
                    self.assertEqual(read(0x300000, offset), 0xff000000 + offset + width)

            # Narrower colour formats share the texture types' layouts:
            # ABGR1555 is A1B5G5R5, BGR565 B5G6R5, each from bit 0.
            for format, mask, expected in [(4, 0xffff, 0xba21), (7, 0xffff, 0xba10),
                                           (29, 0xffff, 0x40c0), (30, 0xff, 0xc0)]:
                generic = (bytes.fromhex('7d1e00b00100b400000000002400 1a3802360000000015001d')
                           + struct.pack('<QI', (format << 12) | (1 << 4), 0x300000)
                           + bytes([27, 18]))
                setup = bytearray(self.render_setup())
                struct.pack_into('<HH', setup, 2, 4, 4)
                struct.pack_into('<Q', setup, 44, 0x100101010000)
                struct.pack_into('<I', setup, len(setup) - 4, 0x6200b4 + len(generic))
                data = setup + bytes.fromhex('170000 0d')
                write(0x240000, 0, 0xff8040c0)
                write(0x300000, 0, 0)
                qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
                qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
                write(CORE, 0x164, 0x640000)
                write(CORE, 0x16c, 0x640000 + len(data))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x50), 1)
                write(CORE, 0x58, 1)
                self.assertEqual(read(0x300000, 0) & mask, expected, format)

        self.run_qtest(check)

    def test_f16_target(self):
        # A 64 bpp RGBA16F target (64x32 tiles) loads an RGBA8 pixel into
        # the f16 tile buffer and stores it as RGBA16F, eight bytes a texel.
        def check(qt, read, write, asserted):
            generic = (bytes.fromhex('7d1e00b00100b400000000002400 1a3802360000000015001d')
                       + struct.pack('<QI', (18 << 12) | (1 << 4), 0x300000)
                       + bytes([27, 18]))
            setup = bytearray(self.render_setup())
            struct.pack_into('<HH', setup, 2, 4, 4)
            setup[6] = 0x41                         # maximum 64 bpp
            setup[19:21] = bytes([0x91, 0x01])      # RT0 64 bpp, 16F
            struct.pack_into('<Q', setup, 44, 0x100101010000)
            struct.pack_into('<I', setup, len(setup) - 4, 0x6200b4 + len(generic))
            data = setup + bytes.fromhex('170000 0d')
            write(0x240000, 0, 0xff0080ff)
            qt('writeb 0x560000 18')
            qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
            qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
            write(CORE, 0x164, 0x640000)
            write(CORE, 0x16c, 0x640000 + len(data))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x50), 1)
            half = struct.unpack('<Q', struct.pack('<4e', 1.0, 128 / 255, 0, 1.0))[0]
            self.assertEqual(read(0x300000, 0) | read(0x300000, 4) << 32, half)

        self.run_qtest(check)

    def test_tfu_raster_to_uif(self):
        def check(qt, read, write, asserted):
            write(HUB, 0x64, 2)  # HUB_INT_TFUC
            write(HUB, 0x40c, 0x200000)
            write(HUB, 0x414, 720)
            write(HUB, 0x41c, 0x500030)
            write(HUB, 0x420, 720 << 16 | 720)
            samples = [(0, 0, 0), (3, 3, 60), (4, 4, 192), (32, 0, 92160),
                       (719, 719, (22 * 360 + 89 * 4 + 1) * 256 + 252)]
            for x, y, offset in samples:
                write(0x200000, (y * 720 + x) * 4, 0x55000000 + offset)
            write(HUB, 0x408, 0x3a01)  # R32F bitwise copy, IOC
            self.assertTrue(read(HUB, 0x400) & 1)
            self.assertFalse(asserted())
            qt('clock_step 10000000')
            for x, y, offset in samples:
                self.assertEqual(read(0x500000, offset), 0x55000000 + offset)
            self.assertEqual((read(HUB, 0x400) >> 16) & 255, 1)
            self.assertFalse(read(HUB, 0x400) & 1)
            self.assertEqual(read(HUB, 0x50), 2)
            self.assertTrue(asserted())
            write(HUB, 0x58, 2)
            self.assertFalse(asserted())
            # Read-only destination cannot retire a second conversion.
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0401)
            write(0x100000, 0x200 * 4, 0x30000200)
            write(0x100000, 0x500 * 4, 0x10000500)
            write(HUB, 0x408, 0x3a01)
            qt('clock_step 10000000')
            self.assertEqual(read(HUB, 0x1234), 0x500000)
            self.assertEqual(read(HUB, 0x122c), 5 << 5)
            self.assertEqual(read(HUB, 0x50), 0x20)
            self.assertEqual((read(HUB, 0x400) >> 16) & 255, 1)

        self.run_qtest(check)

    def test_tfu_mipmaps(self):
        # An 8x8 RGBA8 raster to one UB-linear column with two generated
        # levels: 4x4 and 2x2 linear tiles 64 and 128 bytes below level 0.
        def check(qt, read, write, asserted):
            write(HUB, 0x40c, 0x200000)
            write(HUB, 0x414, 8)
            write(HUB, 0x41c, 0x500020)
            write(HUB, 0x420, 8 << 16 | 8)
            for x, y, value in [(0, 0, 0x10), (1, 0, 0x20), (0, 1, 0x30),
                                (1, 1, 0x40)]:
                write(0x200000, (y * 8 + x) * 4, value * 0x01010101)
            write(HUB, 0x408, 2 << 5 | 4 << 9 | 1)
            qt('clock_step 10000000')
            self.assertEqual(read(0x500000, 4), 0x20202020)
            self.assertEqual(read(0x4fffc0, 0), 0x28282828)
            self.assertEqual(read(0x4fff80, 0), 0x0a0a0a0a)
            self.assertEqual(read(HUB, 0x50) & 2, 2)

        self.run_qtest(check)

    def test_tfu_overwrites_code(self):
        # The A72s call a function and store its result in a loop; once the
        # TFU has written another function over it, they run that one.
        def check(qt, read, write, asserted):
            def wait(expected):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if read(0x100000, 0) == expected:
                        return
                self.fail(f'returned {read(0x100000, 0)}, not {expected}')

            loop = [0xd2a00401, 0xd2a00202,  # x1 = 0x200000, x2 = 0x100000
                    0xd63f0020, 0xb9000040,  # blr x1; str w0, [x2]
                    0x17fffffe]              # b -8
            for i, word in enumerate(loop):
                write(0, i * 4, word)
            for i in range(0, 256, 8):
                for base, value in (0x200000, 1), (0x300000, 2):
                    write(base, i, 0x52800000 | value << 5)  # mov w0, #value
                    write(base, i + 4, 0xd65f03c0)           # ret
            write(0xfe00b000, 0, 1 << 12)  # ARMC_CONTROL starts the A72s
            wait(1)
            write(HUB, 0x40c, 0x300000)
            write(HUB, 0x414, 8)
            write(HUB, 0x41c, 0x200020)
            write(HUB, 0x420, 8 << 16 | 8)
            write(HUB, 0x408, 4 << 9 | 1)
            wait(2)

        self.run_qtest(check, accel='tcg')

    def test_tile_reload(self):
        def check(qt, read, write, asserted):
            # A load spanning two pages must preserve every untouched pixel.
            generic = bytes.fromhex('7d 1e00b01100b4000000800f3000 1a 3802 3600000000 '
                                    '1500 1d00b00100b400000000002400 1b12')
            data = self.render_setup()[:-4] + struct.pack('<I', 0x6200b4 + len(generic))
            data += bytes.fromhex('170000 0d')
            qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
            qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
            qt('writeb 0x560000 18')
            for x in (0, 31, 32, 63):
                write(0x300f80, x * 4, 0x7f112200 | x)
            write(CORE, 0x164, 0x640000)
            write(CORE, 0x16c, 0x640000 + len(data))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x138), 1)
            for x in (0, 31, 32, 63):
                self.assertEqual(read(0x240000, x * 4), 0x7f002211 | (x << 16))

        self.run_qtest(check)

    def test_zs_transfer(self):
        def check(qt, read, write, asserted):
            for buf, expected in [(9, 0x123456dd), (10, 0xaabbcc78), (11, 0x12345678)]:
                fmt = (2880 << 28) | (43 << 12)
                generic = (bytes([125, 30]) + struct.pack('<QI', fmt | 11, 0x240000)
                           + bytes.fromhex('1a3802360000000015001d')
                           + struct.pack('<QI', fmt | buf, 0x340000) + bytes([27, 18]))
                data = self.render_setup()[:-4] + struct.pack('<I', 0x6200b4 + len(generic))
                data += bytes.fromhex('170000 0d')
                qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
                qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
                qt('writeb 0x560000 18')
                write(0x240000, 0, 0x12345678)
                write(0x340000, 0, 0xaabbccdd)
                write(CORE, 0x164, 0x640000)
                write(CORE, 0x16c, 0x640000 + len(data))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x50), 1)
                self.assertEqual(read(0x340000, 0), expected)
                write(CORE, 0x58, 1)

        self.run_qtest(check)

    def test_parallel_tiles(self):
        def check(qt, read, write, asserted):
            # Two adjacent supertiles straddle a tile-list page boundary.
            # The first may store; the second faults before its work retires.
            generic = bytes.fromhex('7d1a3802360000000015001d00b01100b40000000000240019031b12')
            data = bytearray(self.render_setup())
            struct.pack_into('<I', data, 39, 0x560fc0)
            struct.pack_into('<I', data, 11, 0xff332211)
            data += bytes.fromhex('170000 170100 0d')
            qt(f'write 0x640000 {len(data)} 0x{data.hex()}')
            qt(f'write 0x6200b4 {len(generic)} 0x{generic.hex()}')
            qt('writeb 0x560fc0 18')
            qt('writeb 0x561000 18')
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            for page in [0x640, 0x620, 0x560, *range(0x240, 0x270)]:
                write(0x100000, page * 4, 0x30000000 | page)
            write(CORE, 0x164, 0x640000)

            def submit():
                write(CORE, 0x16c, 0x640000 + len(data))
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    qt('clock_step 10000')
                    if read(HUB, 0x50) or read(CORE, 0x50):
                        return
                self.fail('tile work did not retire or fault')

            submit()
            self.assertTrue(asserted())
            self.assertEqual(read(HUB, 0x1234), 0x561000)
            self.assertEqual(read(CORE, 0x114), 0x640069)
            self.assertEqual(read(CORE, 0x138), 0)
            self.assertEqual(read(0x240000, 0), 0xff112233)
            self.assertEqual(read(0x240000, 256), 0)
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 0x561 * 4, 0x30000561)
            submit()
            self.assertEqual(read(CORE, 0x138), 1)
            self.assertEqual(read(0x240000, 256), 0xff112233)
            write(CORE, 0x16c, 0x640000 + len(data))
            qt('clock_step 1')
            write(0xfe100000, 0x10c, 0x5a000000)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x50), 0)
            self.assertEqual(read(CORE, 0x138), 0)

        self.run_qtest(check)

    def test_render_store_fault(self):
        def check(qt, read, write, asserted):
            # An empty list still stores the clear colour. Reject a read-only
            # render target before it is modified or FRDONE reaches the CPU.
            rcl = self.render_setup() + bytes.fromhex('170000 0d')
            generic = bytes.fromhex('7d1a3802360000000015001d00b01100b40000000000240019031b12')
            qt(f'write 0x200000 {len(rcl)} 0x{rcl.hex()}')
            qt(f'write 0x3000b4 {len(generic)} 0x{generic.hex()}')
            qt('writeb 0x400000 18')
            write(0x500000, 0, 0xdeadbeef)
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0401)
            write(HUB, 0x64, 0x20)
            for va, pa in [(0x640, 0x200), (0x620, 0x300), (0x560, 0x400), (0x240, 0x500)]:
                write(0x100000, va * 4, 0x10000000 | pa)
            write(CORE, 0x164, 0x640000)
            write(CORE, 0x16c, 0x640000 + len(rcl))
            qt('clock_step 10000')
            self.assertTrue(asserted())
            self.assertEqual(read(HUB, 0x1234), 0x240000)
            self.assertEqual(read(HUB, 0x122c), 3 << 5)  # TLB
            self.assertEqual(read(0x500000, 0), 0xdeadbeef)
            self.assertEqual(read(CORE, 0x50), 0)
            self.assertEqual(read(CORE, 0x138), 0)

        self.run_qtest(check)

    def test_render_setup(self):
        def check(qt, read, write, asserted):
            data = self.render_setup() + bytes([0])
            qt(f'write 0x4000 {len(data)} 0x{data.hex()}')
            write(CORE, 0x164, 0x4000)
            write(CORE, 0x16c, 0x4000 + len(data))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x114), 0x4066)
            self.assertEqual(read(CORE, 0x50), 0)

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'render.trace'
            self.run_qtest(check, trace)
            self.assertIn('720x720 base 0x00560000 generic 0x006200b4..0x006200d0',
                          trace.read_text())

    def test_draw_state(self):
        def check(qt, read, write, asserted):
            # Mesa's 720x720 triangle draw through VCM cache setup.
            cmd = bytes.fromhex(
                '7700 7800000000cf02cf02 13 5c00000000 06 '
                '6b00000000d002d002 60037000 680000803f 690000803f '
                '6e0000b4470000b447 6f0000003f0000003f 6d000000000000803f '
                '6c0068010000680100 5700000000 560000000000000000 '
                '61 63 58 4a00 5c00000000 5b0f00803f 4744')
            write(CORE, 0x15c, 0x600002)
            write(CORE, 0x170, 0x560000)
            write(CORE, 0x174, 0x85000)
            write(CORE, 0x160, 0x1000)
            qt(f'write 0x1000 {len(cmd)} 0x{cmd.hex()}')
            write(CORE, 0x168, 0x1000 + len(cmd))
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x106c)
            self.assertEqual(read(CORE, 0x50), 0)
            self.assertFalse(asserted())

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'draw.trace'
            self.run_qtest(check, trace)
            log = trace.read_text()
            self.assertIn('grid 12x12x1', log)
            self.assertIn('state 107 value 0x02d002d000000000', log)
            self.assertIn('state 108 value 0x0001680000016800', log)
            self.assertIn('state 96 value 0x0000000000007003', log)
            self.assertIn('state 71 value 0x0000000000000044', log)

    def test_start_binning(self):
        def check(qt, read, write, asserted):
            write(CORE, 0x15c, 0x600002)
            write(CORE, 0x170, 0x560000)
            write(CORE, 0x160, 0x1000)
            for layers, flags, block, pool_used in [
                    (1, 0, 0, 0x5000),       # 12x12, 64 bytes per tile
                    (2, 0, 1, 0xb000),       # two layers, 128 bytes per tile
                    (1, 0x40, 0, 0xb000),    # 4x MSAA, 23x23
                    (1, 0x80, 0, 0x7000),    # double buffered, 12x23
                    (1, 0x11, 0, 0xb000)]:   # two 64-bit targets
                cmd = bytes([119, layers - 1, 120, block << 2, flags, 0, 0,
                             0xcf, 2, 0xcf, 2, 19, 92, 0, 0, 0, 0, 6, 0])
                qt(f'write 0x1000 {len(cmd)} 0x{cmd.hex()}')
                write(CORE, 0x174, 0x85000)
                write(CORE, 0x168, 0x1000 + len(cmd))
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x110), 0x1012)
                self.assertEqual(read(CORE, 0x300), 0x560000 + pool_used)
                self.assertEqual(read(CORE, 0x304), 0x85000 - pool_used)
                self.assertEqual(read(CORE, 0x50), 0)
            # Insufficient or wrapping pools cannot consume memory or retire.
            for base, size in [(0x560000, 4096), (0xfffff000, 0x85000)]:
                write(CORE, 0x170, base)
                write(CORE, 0x174, size)
                write(CORE, 0x168, 0x1013)
                qt('clock_step 10000')
                self.assertEqual(read(CORE, 0x110), 0x1011)
                self.assertEqual(read(CORE, 0x300), base)
                self.assertEqual(read(CORE, 0x304), size)
                self.assertEqual(read(CORE, 0x50), 0)

        self.run_qtest(check)

    def test_binning_config(self):
        def check(qt, read, write, asserted):
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            write(0x100000, 4, 0x30000200)
            # Two layers, one render target, 720x720, START TILE BINNING.
            qt('write 0x200ffa 6 0x770178000000')
            write(CORE, 0x160, 0x1ffa)
            write(CORE, 0x168, 0x2006)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x1ffc)
            self.assertEqual(read(HUB, 0x1234), 0x2000)
            self.assertTrue(asserted())
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            write(0x100000, 8, 0x30000400)
            qt('write 0x400000 6 0x00cf02cf0206')
            write(CORE, 0x168, 0x2006)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x2005)
            self.assertFalse(asserted())
            self.assertEqual(read(CORE, 0x50), 0)

        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / 'bin.trace'
            self.run_qtest(check, trace)
            lines = [line for line in trace.read_text().splitlines() if 'bin_config' in line]
            self.assertEqual(len(lines), 1, lines)
            self.assertIn('layers 2 size 720x720 targets 1', lines[0])

    def test_command_fetch(self):
        def check(qt, read, write, asserted):
            # Page table at 1 MiB. Consecutive virtual pages are discontiguous.
            write(HUB, 0x1204, 0x100)
            write(HUB, 0x1200, 0xd0001)
            write(HUB, 0x64, 0x10)
            for page, physical in [(1, 0x200), (2, 0x400), (3, 0x500)]:
                write(0x100000, page * 4, 0x30000000 | physical)
            # Branch to sub-list straddling pages. Return to an unsupported
            # packet; the engine must stop there without faking a fence.
            qt('write 0x200ffe 2 0x1100')
            qt('write 0x400000 4 0x300000ff')
            qt('write 0x500000 2 0x0112')
            write(CORE, 0x160, 0x1ffe)
            write(CORE, 0x168, 0x2004)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x110), 0x2003)
            self.assertEqual(read(CORE, 0x118), 0x2003)
            self.assertEqual(read(CORE, 0x50), 0)
            self.assertFalse(asserted())
            # Run the same cross-page sub-list independently on CT1.
            write(CORE, 0x164, 0x1ffe)
            write(CORE, 0x16c, 0x2004)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x114), 0x2003)
            self.assertEqual(read(CORE, 0x11c), 0x2003)
            self.assertEqual(read(CORE, 0x50), 0)
            # CT1 starts on an unmapped page. Read fault and interrupt must
            # not overwrite CT0's current address or move CT1 past the fault.
            write(CORE, 0x164, 0x4080)
            write(CORE, 0x16c, 0x4084)
            qt('clock_step 10000')
            self.assertEqual(read(CORE, 0x114), 0x4080)
            self.assertEqual(read(CORE, 0x110), 0x2003)
            self.assertEqual(read(HUB, 0x1234), 0x4080)
            self.assertEqual(read(HUB, 0x122c) >> 5, 4)
            self.assertTrue(read(HUB, 0x1200) & (1 << 20))
            self.assertTrue(asserted())
            write(HUB, 0x58, 0x10)
            write(HUB, 0x1200, read(HUB, 0x1200))
            self.assertFalse(asserted())
            self.assertFalse(read(HUB, 0x1200) & (1 << 20))

            # A cyclic list yields to QEMU so the other queue can progress.
            qt('write 0x500000 5 0x1000300000')
            write(CORE, 0x160, 0x3000)
            write(CORE, 0x168, 0x3005)
            qt('clock_step 5000')
            self.assertEqual(read(CORE, 0x110), 0x3000)
            # The second byte of CT1's branch operand is on an invalid page.
            qt('write 0x500ffe 2 0x1012')
            write(CORE, 0x164, 0x3ffe)
            write(CORE, 0x16c, 0x4003)
            qt('clock_step 2000')
            self.assertEqual(read(HUB, 0x1234), 0x4000)
            self.assertEqual(read(CORE, 0x114), 0x3ffe)
            self.assertEqual(read(CORE, 0x50), 0)

        self.run_qtest(check)


class V3DProbeHostGPU(V3DProbe):
    """The same jobs and expected pixels with render jobs on the host GPU.

    Jobs the host path does not reproduce fall back to software, so every
    test must pass either way; the summary says which drew on the host.
    """
    extra = ['-global', 'bcm2711-v3d.host-gpu=on']
    summary = []

    def run_qtest(self, check, trace=None, accel='qtest'):
        with tempfile.TemporaryDirectory() as tmp:
            log = trace or os.path.join(tmp, 'trace.log')
            super().run_qtest(check, log, accel)
            text = Path(log).read_text(errors='replace') if Path(log).exists() else ''
        hosted = text.count('bcm2711_v3d_host_frame')
        fallbacks = sorted({line.split('software render: ', 1)[1].strip()
                            for line in text.splitlines()
                            if 'software render: ' in line})
        self.summary.append((self.id().rsplit('.', 1)[-1], hosted, fallbacks))

    @classmethod
    def tearDownClass(cls):
        for name, hosted, fallbacks in cls.summary:
            print(f'{name}: {hosted} host frames', *fallbacks, sep='; ')


if __name__ == '__main__':
    unittest.main()
