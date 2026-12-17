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
    @unittest.skipUnless(os.getenv('GBC_SESSION_SD'), 'needs a review card')
    def test_render_node(self):
        card = Path(os.environ['GBC_SESSION_SD']).resolve(strict=True)
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-cm4-aio',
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
                    if not sent and b'[root@BATOCERA /userdata/system]#' in text:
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

    def run_qtest(self, check, trace=None):
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-cm4-aio',
                '-display', 'none', '-serial', 'none', '-monitor', 'none',
                '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null']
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
            self.assertEqual(qt('readb 0x300025'), 36)
            self.assertEqual(qt('readb 0x30002f'), 18)
            for addr in (0x300040, 0x400000, 0x5003c0):
                self.assertEqual(qt(f'readb {addr:#x}'), 18)
            write(CORE, 0x58, 2)
            self.assertFalse(asserted())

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


if __name__ == '__main__':
    unittest.main()
