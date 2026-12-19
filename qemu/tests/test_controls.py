"""Exercise board controls via QMP and stereo transmission via qtest."""
from pathlib import Path
import json
import select
import socket
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Controls(unittest.TestCase):
    def test_controls(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            args = [str(ROOT / 'qemu-src/build/qemu-system-aarch64'),
                    '-M', 'gbc-rpi-cm4-aio', '-display', 'none', '-serial', 'none',
                    '-no-shutdown', '-accel', 'qtest', '-qtest', 'stdio', '-qtest-log', '/dev/null',
                    '-qmp', 'unix:monitor,server=on,wait=off',
                    '-chardev', 'socket,id=pcm-out,path=audio,server=on,wait=off']
            with subprocess.Popen(args, cwd=tmp, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as proc:
                try:
                    def qt(line):
                        proc.stdin.write(line + '\n')
                        proc.stdin.flush()
                        reply = proc.stdout.readline().split()
                        self.assertTrue(reply and reply[0] == 'OK', (line, reply))
                        return int(reply[1], 0) if len(reply) > 1 else None

                    qt('clock_step 1')
                    with socket.socket(socket.AF_UNIX) as mon, socket.socket(socket.AF_UNIX) as audio:
                        mon.settimeout(5)
                        audio.settimeout(5)
                        mon.connect(tmp + '/monitor')
                        audio.connect(tmp + '/audio')
                        with mon.makefile('rb') as f:
                            self.assertIn('QMP', json.loads(f.readline()))

                            def command(cmd, **kw):
                                mon.sendall(json.dumps({'execute': cmd, 'arguments': kw}).encode() + b'\n')
                                while True:
                                    result = json.loads(f.readline())
                                    self.assertNotIn('error', result)
                                    if 'return' in result:
                                        return result['return']

                            command('qmp_capabilities')
                            qt('writel 0xfe2000e8 1')  # pull GPIO16 up
                            for down in (True, False):
                                command('qom-set', path='/machine', property='key-a', value=down)
                                self.assertEqual(bool(qt('readl 0xfe200034') & (1 << 16)), not down)
                            # SW1 grounds GPIO5; GPIO11 holds the rail after opening SW1.
                            switch = dict(path='/machine', property='power-switch')
                            self.assertTrue(command('qom-get', **switch))
                            self.assertFalse(qt('readl 0xfe200034') & 32)
                            qt('writel 0xfe200004 8')
                            qt('writel 0xfe20001c 0x800')
                            command('qom-set', **switch, value=False)
                            self.assertTrue(qt('readl 0xfe200034') & 32)
                            self.assertTrue(command('query-status')['running'])
                            qt('writel 0xfe200028 0x800')
                            for _ in range(20):
                                if command('query-status')['status'] == 'shutdown':
                                    break
                            else:
                                self.fail('GPIO11 did not cut power')
                            command('qom-set', **switch, value=True)
                            command('system_reset')
                            command('cont')
                            self.assertTrue(command('query-status')['running'])
                            self.assertFalse(qt('readl 0xfe200034') & 32)
                            # 54 MHz / 36 / 32 = 46875 stereo frames/s.
                            qt('writel 0xfe10109c 0x5a024000')
                            qt('writel 0xfe101098 0x5a000011')
                            qt('writel 0xfe203008 0x01007c10')
                            qt('writel 0xfe203010 0x40184118')
                            qt('writel 0xfe203000 0x02000005')
                            for _ in range(16):
                                for _ in range(16):
                                    qt('writel 0xfe203004 0x80007fff')
                                qt('clock_step 341334')
                            packet = audio.recv(1032, socket.MSG_WAITALL)
                            self.assertEqual(packet, struct.pack('<4sI', b'PCM1', 46875) +
                                             struct.pack('<hh', 32767, -32768) * 256)
                            # DREQ 2 paces a contiguous stereo ramp through the FIFO.
                            qt('writel 0xfe203000 0')
                            ramp = b''.join(struct.pack('<hh', i, -i) for i in range(768))
                            cb = struct.pack('<8I', 0x20140, 0x200000, 0x7e203004,
                                             len(ramp), 0, 0, 0, 0)
                            qt(f'write 0x100000 32 0x{cb.hex()}')
                            qt(f'write 0x200000 {len(ramp)} 0x{ramp.hex()}')
                            qt('writel 0xfe007004 0x100000')
                            qt('writel 0xfe007000 1')
                            qt('writel 0xfe203000 0x205')
                            elapsed = 0
                            for packet in range(1, 4):
                                due = (packet * 256 * 10**9 + 46874) // 46875
                                qt(f'clock_step {due - elapsed - 1}')
                                self.assertFalse(select.select([audio], [], [], 0)[0])
                                qt('clock_step 1')
                                elapsed = due
                                self.assertEqual(audio.recv(1032, socket.MSG_WAITALL),
                                                 struct.pack('<4sI', b'PCM1', 46875) +
                                                 ramp[(packet - 1)*1024:packet*1024])
                                self.assertFalse(qt('readl 0xfe203000') & (1 << 15))
                            # Frames written after their slots go out on arrival;
                            # a slot still empty 4 ms on is an underrun.
                            qt('writel 0xfe203000 0')
                            qt('writel 0xfe203000 0x02000005')
                            qt('clock_step 2000000')
                            for _ in range(32):
                                qt('writel 0xfe203004 0x00010001')
                            cs = qt('readl 0xfe203000')
                            self.assertTrue(cs & (1 << 21))
                            self.assertFalse(cs & (1 << 15))
                            qt('clock_step 5000000')
                            self.assertTrue(qt('readl 0xfe203000') & (1 << 15))
                            command('system_reset')
                            command('query-status')
                            self.assertEqual(qt('readl 0xfe203010'), 0)
                finally:
                    proc.kill()


if __name__ == '__main__':
    unittest.main()
