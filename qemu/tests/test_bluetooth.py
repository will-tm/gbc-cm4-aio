"""CYW43455 Bluetooth controller on UART0's GPIO32/33 pads, via qtest."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]

GPFSEL3 = 0xfe20000c        # GPIO30..39
ALT3 = 7
UART0 = 0xfe201000
DR, FR, LCRH, CR = 0x00, 0x18, 0x2c, 0x30
FR_RXFE = 1 << 4

RESET = bytes.fromhex('01030c00')
RESET_DONE = bytes.fromhex('040e0401030c00')
READ_VERSION = bytes.fromhex('01011000')
# HCI 5.0, revision 0, LMP 5.0, Broadcom, subversion 0x6119 (BCM4345C0)
VERSION = bytes.fromhex('040e0c010110' '00' '09' '0000' '09' '0f00' '1961')


class Bluetooth(unittest.TestCase):
    def test_hci_over_uart0(self):
        args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                '-M', 'gbc-cm4-aio', '-display', 'none', '-serial', 'none',
                '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null']
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as proc:
            try:
                self.run_checks(proc)
            finally:
                proc.kill()

    def run_checks(self, proc):
        def qt(line):
            proc.stdin.write(line + '\n')
            proc.stdin.flush()
            reply = proc.stdout.readline().split()
            self.assertTrue(reply and reply[0] == 'OK', (line, reply))
            return int(reply[1], 0) if len(reply) > 1 else None

        def send(data):
            for byte in data:
                qt(f'writel {UART0 + DR:#x} {byte:#x}')

        def receive():
            qt('clock_step 20000000')   # 20 ms: a few hundred bytes at 115200
            out = bytearray()
            while not qt(f'readl {UART0 + FR:#x}') & FR_RXFE:
                out.append(qt(f'readl {UART0 + DR:#x}') & 0xff)
            return bytes(out)

        def pads(fsel):
            qt(f'writel {GPFSEL3:#x} {(fsel << 6) | (fsel << 9):#x}')

        qt(f'writel {UART0 + LCRH:#x} 0x70')    # 8N1, FIFOs on
        qt(f'writel {UART0 + CR:#x} 0x301')     # UART, TX and RX enabled
        pads(ALT3)

        # BT_REG_ON low: the chip is held in reset and says nothing.
        send(RESET)
        self.assertEqual(receive(), b'')

        qt('set_irq_in /machine/bt reg-on 0 1')
        send(RESET)
        self.assertEqual(receive(), RESET_DONE)
        send(READ_VERSION)
        self.assertEqual(receive(), VERSION)

        # A command split across writes still parses as one packet.
        send(RESET[:2])
        self.assertEqual(receive(), b'')
        send(RESET[2:])
        self.assertEqual(receive(), RESET_DONE)

        # With GPIO32/33 on another function UART0 does not reach the chip.
        pads(0)
        send(RESET)
        self.assertEqual(receive(), b'')
        pads(ALT3)
        send(RESET)
        self.assertEqual(receive(), RESET_DONE)

        # An unknown command completes with status 0x01.
        send(bytes.fromhex('01ff3f00'))
        self.assertEqual(receive(), bytes.fromhex('040e0401ff3f01'))


if __name__ == '__main__':
    unittest.main()
