"""CYW43455 Bluetooth controller on UART0's GPIO32/33 pads, via qtest."""
from pathlib import Path
import json
import socket
import struct
import subprocess
import tempfile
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
                '-M', 'gbc-rpi-cm4-aio', '-display', 'none', '-serial', 'none',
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


    def test_gamepad(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                    '-M', 'gbc-rpi-cm4-aio', '-display', 'none', '-serial', 'none',
                    '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null',
                    '-qmp', 'unix:monitor,server=on,wait=off']
            with subprocess.Popen(args, cwd=tmp, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    self.run_gamepad(proc, tmp)
                finally:
                    proc.kill()

    def run_gamepad(self, proc, tmp):
        def qt(line):
            proc.stdin.write(line + '\n')
            proc.stdin.flush()
            reply = proc.stdout.readline().split()
            self.assertTrue(reply and reply[0] == 'OK', (line, reply))
            return int(reply[1], 0) if len(reply) > 1 else None

        def send(data):
            for byte in data:
                qt(f'writel {UART0 + DR:#x} {byte:#x}')

        def receive(ms=60):
            # The PL011 holds 32 bytes, 2.8 ms at 115200: drain every 1 ms
            out = bytearray()
            for _ in range(ms):
                qt('clock_step 1000000')
                while not qt(f'readl {UART0 + FR:#x}') & FR_RXFE:
                    out.append(qt(f'readl {UART0 + DR:#x}') & 0xff)
            return bytes(out)

        def acl(cid, payload):
            frame = struct.pack('<HH', len(payload), cid) + payload
            return bytes([0x02]) + struct.pack('<HH', 0x200b, len(frame)) + frame

        qt('clock_step 1')
        mon = socket.socket(socket.AF_UNIX)
        mon.settimeout(5)
        mon.connect(tmp + '/monitor')
        f = mon.makefile('rb')
        f.readline()

        def qom_set(prop, value):
            mon.sendall(json.dumps({'execute': 'qom-set', 'arguments': {
                'path': '/machine/bt', 'property': prop, 'value': value}}).encode() + b'\n')
            while 'return' not in (r := json.loads(f.readline())):
                self.assertNotIn('error', r)

        mon.sendall(b'{"execute": "qmp_capabilities"}\n')
        f.readline()
        qt(f'writel {UART0 + LCRH:#x} 0x70')
        qt(f'writel {UART0 + CR:#x} 0x301')
        qt(f'writel {GPFSEL3:#x} {(ALT3 << 6) | (ALT3 << 9):#x}')
        qt('set_irq_in /machine/bt reg-on 0 1')
        send(RESET)
        self.assertEqual(receive(), RESET_DONE)
        send(bytes.fromhex('01560c0101'))        # Write Simple Pairing Mode
        send(bytes.fromhex('01450c0102'))        # Write Inquiry Mode: extended
        receive()

        # Switched on, an inquiry finds it, with its name in the EIR
        qom_set('gamepad', True)
        send(bytes.fromhex('0101040533' '8b9e' '0100'))
        out = receive()
        self.assertIn(bytes.fromhex('042fff01' '010043424702'), out)
        self.assertIn(b'Virtual Gamepad', out)

        # Its page: an ACL link with handle 0x000b
        send(bytes.fromhex('0105040d' '010043424702' '18cc' '01' '00' '0000' '00'))
        self.assertIn(bytes.fromhex('04030b00' '0b00' '010043424702' '0100'), receive())

        # An L2CAP channel to SDP, configured both ways
        send(acl(1, bytes.fromhex('02010400' '0100' '4000')))
        out = receive()
        self.assertIn(bytes.fromhex('03010800' '4000' '4000' '0000' '0000'), out)
        # Its own Configuration Request: MTU 672 for our CID 0x40
        ident = out[out.index(bytes.fromhex('0800' '4000' '0000' '0102a002')) - 1]
        send(acl(1, bytes.fromhex('04020400' '4000' '0000')))
        send(acl(1, bytes([0x05, ident]) + bytes.fromhex('0600' '4000' '0000' '0000')))
        self.assertIn(bytes.fromhex('05020600' '4000' '0000' '0000'), receive())

        # SDP: the HID record's report descriptor (a gamepad)
        send(acl(0x40, bytes.fromhex('060001000f' '3503191124' '03f0' '35050a0000ffff' '00')))
        out = receive(100)
        self.assertIn(bytes.fromhex('07' '0001'), out)
        self.assertIn(bytes.fromhex('05010905a101'), out)

        # The interrupt channel; a pressed button 1 is an input report
        send(acl(1, bytes.fromhex('02030400' '1300' '4100')))
        out = receive()
        ident = out[out.index(bytes.fromhex('0800' '4100' '0000' '0102a002')) - 1]
        send(acl(1, bytes.fromhex('04040400' '4100' '0000')))
        send(acl(1, bytes([0x05, ident]) + bytes.fromhex('0600' '4100' '0000' '0000')))
        receive()
        qom_set('gamepad-input', 0x80001)
        self.assertIn(bytes.fromhex('0600' '4100' 'a1' '0100' '08' '0000'), receive())

        # Off, it drops the link: Disconnection Complete, remote user
        qom_set('gamepad', False)
        self.assertIn(bytes.fromhex('0405' '04' '00' '0b00' '13'), receive())

        # Paired (Just Works), it keeps the link key
        pad = '010043424702'
        qom_set('gamepad', True)
        send(bytes.fromhex('0105040d' + pad + '18cc' '01' '00' '0000' '00'))
        send(bytes.fromhex('01110402' '0b00'))          # Authentication Requested
        self.assertIn(bytes.fromhex('041706' + pad), receive())
        send(bytes.fromhex('010c0406' + pad))           # no key
        self.assertIn(bytes.fromhex('043106' + pad), receive())
        send(bytes.fromhex('012b0409' + pad + '030000'))
        self.assertIn(bytes.fromhex('04330a' + pad), receive())
        send(bytes.fromhex('012c0406' + pad))
        out = receive()
        notify = bytes.fromhex('041817' + pad)
        key = out[out.index(notify) + len(notify):][:16]
        qom_set('gamepad', False)
        receive()

        # Switched on, it pages the host as soon as that scans for pages
        request = bytes.fromhex('04040a' + pad + '082500' '01')
        qom_set('gamepad', True)
        self.assertNotIn(request, receive())
        send(bytes.fromhex('011a0c01' '02'))            # Write Scan Enable
        self.assertIn(request, receive())
        send(bytes.fromhex('01090407' + pad + '01'))    # Accept Connection
        out = receive()
        self.assertIn(bytes.fromhex('04030b00' '0b00' + pad + '0100'), out)
        self.assertIn(bytes.fromhex('041706' + pad), out)

        # It encrypts, then opens the HID control and interrupt channels
        send(bytes.fromhex('010b0416' + pad) + key)
        out = receive()
        self.assertIn(bytes.fromhex('040804' '00' '0b00' '01'), out)
        for psm, ours, host in ('1100', '4000', '5000'), ('1300', '4100', '5100'):
            opening = bytes.fromhex('0400' + psm + ours)
            ident = out[out.index(opening) - 1]
            send(acl(1, bytes([0x03, ident]) +
                     bytes.fromhex('0800' + host + ours + '0000' '0000')))
            out = receive()
            ident = out[out.index(bytes.fromhex('0800' + host + '0000' '0102a002')) - 1]
            send(acl(1, bytes.fromhex('04050400' + ours + '0000')))
            send(acl(1, bytes([0x05, ident]) +
                     bytes.fromhex('0600' + ours + '0000' '0000')))
            out = receive()
        qom_set('gamepad-input', 0x80002)
        self.assertIn(bytes.fromhex('0600' '5100' 'a1' '0200' '08' '0000'), receive())


if __name__ == '__main__':
    unittest.main()
