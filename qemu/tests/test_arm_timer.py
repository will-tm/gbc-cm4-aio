"""Isolate the CM4's A72 counter and PPI timing with one ns per instruction."""
from pathlib import Path
import selectors
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

# virt supplies a PL011 and GICv2 without firmware or unrelated bus activity.
REPORT = [0xd53be023, 0xcb010063,  # x3 = CNTPCT_EL0 - x1
          0x39000003, 0x53087c63, 0x39000003]  # UART low and high bytes
PROBE = [0xd2a12000, 0xd53be021,  # x0 = PL011, x1 = CNTPCT_EL0
         0x52942402, 0x72a000e2,  # w2 = 500000
         0x71000442, 0x54ffffe1,  # subs w2,w2,#1; b.ne -4
         *REPORT,
         0xd2a10004, 0x52800025, 0xb9000085,  # GICD_CTLR = 1
         0x52a80006, 0xb9010086,  # enable PPI 30
         0xd2a10024, 0xb9000085, 0x52801fe6, 0xb9000486,  # GICC enable, PMR=255
         0xd53be021, 0xd29a5e02, 0x8b020022,  # x2 = CNTPCT_EL0 + 54000
         0xd51be242, 0xd51be225,  # CNTP_CVAL_EL0 = x2; CNTP_CTL_EL0 = 1
         0xd5033fdf, 0xd503207f,  # isb; wfi
         *REPORT, 0x14000000]


class ArmTimer(unittest.TestCase):
    def test_counter_and_wake(self):
        with tempfile.TemporaryDirectory() as tmp:
            bios = Path(tmp) / 'probe.bin'
            bios.write_bytes(struct.pack(f'<{len(PROBE)}I', *PROBE))
            args = [ROOT / 'qemu-src/build/qemu-system-aarch64', '-M',
                    'virt,gic-version=2', '-cpu', 'cortex-a72,cntfrq=54000000',
                    '-icount', 'shift=0,sleep=off', '-bios', bios, '-display',
                    'none', '-monitor', 'none', '-serial', 'stdio']
            with subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=0) as vm, \
                    selectors.DefaultSelector() as sel:
                try:
                    sel.register(vm.stdout, selectors.EVENT_READ)
                    data = b''
                    while len(data) < 4:
                        self.assertTrue(sel.select(5), data)
                        chunk = vm.stdout.read(4 - len(data))
                        self.assertTrue(chunk)
                        data += chunk
                    self.assertEqual(struct.unpack('<HH', data), (54000, 54000))
                finally:
                    vm.kill()


if __name__ == '__main__':
    unittest.main()
