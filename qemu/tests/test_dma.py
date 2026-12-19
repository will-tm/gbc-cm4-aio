"""CM4 RAM transfers via the BCM2711 DMA engines (ARM Peripherals §4)."""
from pathlib import Path
import struct
import subprocess
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
DMA = 0xfe007000
DMA15 = 0xfee05000
INT_STATUS = DMA + 0xfe0
ENABLE = DMA + 0xff0
CB, SRC, DST = 0x100000, 0x200000, 0x300000
ACTIVE, END, INT = 1, 2, 4
INTEN, TDMODE, D_INC, S_INC = 1, 2, 1 << 4, 1 << 8
INC4 = 1 << 12
PROT = 3 << 8  # Linux bcm2835-dma.c: BCM2711_DMA40_PROT


class DMAEngine(unittest.TestCase):
    def setUp(self):
        self.vm = self.enterContext(subprocess.Popen([
            ROOT / 'qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
            '-display', 'none', '-monitor', 'none', '-serial', 'none',
            '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        self.addCleanup(self.vm.kill)
        timeout = threading.Timer(10, self.vm.kill)
        self.addCleanup(timeout.cancel)
        timeout.start()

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

    def block(self, addr, *words):
        data = struct.pack('<8I', *words, *([0] * (8 - len(words))))
        self.qt(f'write {addr:#x} 32 0x{data.hex()}')

    def transfer(self, channel, cb):
        base = DMA15 if channel == 15 else DMA + channel * 0x100
        prot = PROT if 11 <= channel <= 14 else 0
        self.write(base + 4, cb)
        self.write(base, ACTIVE | prot)
        self.qt('clock_step 100000')
        self.assertEqual(self.read(base) & (ACTIVE | END | INT), END | INT)
        self.assertEqual(self.read(base + 4), 0)
        self.assertEqual(self.read(INT_STATUS), 1 << channel)
        self.write(base, END | INT | prot)
        self.assertEqual(self.read(INT_STATUS), 0)

    def test_legacy_wrap_and_chain(self):
        # PAGE=1: the word after 0xffffffff wraps to VC address zero.
        self.write(ENABLE, 0x21007fff)
        self.write(0x7ffffffc, 0x11223344)
        self.write(0, 0xaabbccdd)
        self.block(CB, S_INC | D_INC | INTEN, 0xfffffffc, 0x80000000 | DST,
                   8, 0, 0x40000000 | (CB + 32))
        self.block(CB + 32, S_INC | D_INC, DST, 0xc0000000 | SRC, 8)
        self.transfer(0, 0x80000000 | CB)
        self.assertEqual(self.read(0x40000000 | SRC), 0x11223344)
        self.assertEqual(self.read(0x40000000 | (SRC + 4)), 0xaabbccdd)

    def test_lite_page_and_length(self):
        # PAGELITE=2 applies to the CB and data. Only 16 length bits exist.
        self.write(ENABLE, 0x21007fff)
        self.write(0x80000000 | SRC, 0x11223344)
        self.write(DST + 4, 0xdeadbeef)
        self.block(0x80000000 | CB, S_INC | D_INC | INTEN, 0xc0000000 | SRC,
                   0x40000000 | DST, 0x10004)
        self.transfer(7, 0xc0000000 | CB)
        self.assertEqual(self.read(DST), 0x11223344)
        self.assertEqual(self.read(DST + 4), 0xdeadbeef)

    def test_dma4_signed_stride(self):
        # Full bus 0x4_80000000 aliases low RAM. Y=1 means two rows (Table 58).
        self.write(SRC, 0x11223344)
        self.write(SRC + 4, 0xaabbccdd)
        self.write(0x80000000 | (DST + 4), 0xdeadbeef)
        self.block(CB, INTEN | TDMODE, 0x80000000 | (SRC + 4),
                   0xfff80000 | INC4 | 4, 0x80000000 | DST, 4 << 16 | INC4,
                   1 << 16 | 4)
        self.transfer(11, CB >> 5)
        self.assertEqual(self.read(0x80000000 | DST), 0xaabbccdd)
        self.assertEqual(self.read(0x80000000 | (DST + 4)), 0xdeadbeef)
        self.assertEqual(self.read(0x80000000 | (DST + 8)), 0x11223344)

    def test_dma4_abort_to_next_block(self):
        # Gate reads on an undriven DREQ, then abort to a shifted NEXT_CB.
        base = DMA + 13 * 0x100
        self.write(SRC, 0x11223344)
        self.write(DST, 0xdeadbeef)
        self.block(CB, (1 << 14) | (2 << 9), SRC, INC4, DST, INC4, 4,
                   (CB + 32) >> 5)
        self.block(CB + 32, INTEN, SRC, INC4, DST + 4, INC4, 4)
        self.write(base + 4, CB >> 5)
        self.write(base, ACTIVE | PROT)
        self.qt('clock_step 10000')
        self.assertTrue(self.read(base) & (1 << 6))  # DREQ_STOPS_DMA
        self.write(base, ACTIVE | PROT | (1 << 30))  # ABORT (Table 50)
        self.qt('clock_step 10000')
        self.assertEqual(self.read(base) & (ACTIVE | END | INT), END | INT)
        self.assertEqual(self.read(DST), 0xdeadbeef)
        self.assertEqual(self.read(DST + 4), 0x11223344)

    def test_dma4_fixed_wide_source(self):
        # SRCI.SIZE=1, INC=0 repeats the same 64-bit beat (Table 55).
        self.write(SRC, 1)
        self.write(SRC + 4, 2)
        self.block(CB, INTEN, SRC, 1 << 13, DST, INC4, 16)
        self.transfer(12, CB >> 5)
        self.assertEqual([self.read(DST + i * 4) for i in range(4)], [1, 2, 1, 2])

    def test_legacy_fixed_wide_destination(self):
        # DEST_WIDTH=1, DEST_INC=0 overwrites the same 128 bits (Table 40).
        self.block(SRC, 1, 2, 3, 4, 5, 6, 7, 8)
        self.block(CB, INTEN | S_INC | (1 << 5), SRC, DST, 32)
        self.transfer(1, CB)
        self.assertEqual([self.read(DST + i * 4) for i in range(4)], [5, 6, 7, 8])

    def test_channel15_c0(self):
        # C0 firmware uses DMA4-layout blocks with VC addresses and legacy CS.
        self.write(SRC, 0x11223344)
        self.write(SRC + 4, 0xaabbccdd)
        self.block(CB, INTEN, 0xc0000000 | SRC, 0, 0x80000000 | DST, 0, 8)
        self.transfer(15, (0xc0000000 | CB) >> 5)
        self.assertEqual(self.read(DST), 0x11223344)
        self.assertEqual(self.read(DST + 4), 0xaabbccdd)


if __name__ == '__main__':
    unittest.main()
