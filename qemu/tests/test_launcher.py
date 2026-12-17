"""The web UI and its emulator share one lifetime."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SERVER = [sys.executable, '-I', 'ui/server.py']


class Launcher(unittest.TestCase):
    def setUp(self):
        (ROOT / '.state').mkdir(exist_ok=True)

    def test_busy_port_never_starts_child(self):
        with socket.socket() as sock, tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
            sock.bind(('127.0.0.1', 0))
            sock.listen()
            marker = Path(tmp) / 'started'
            result = subprocess.run([*SERVER, '--port', str(sock.getsockname()[1]),
                                     '--launch', sys.executable, '-c',
                                     'import pathlib,sys; pathlib.Path(sys.argv[1]).touch()',
                                     str(marker)],
                                    cwd=ROOT, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'Address already in use', result.stderr)
            self.assertFalse(marker.exists())

    def test_stop_and_immediate_restart(self):
        port = '0'
        for _ in range(2):
            with tempfile.TemporaryDirectory(dir=ROOT / '.state') as tmp:
                pidfile = Path(tmp) / 'pid'
                args = [*SERVER, '--port', port, '--launch',
                        'qemu-src/build/qemu-system-aarch64', '-M', 'gbc-cm4-aio',
                        '-S', '-snapshot', '-pidfile', str(pidfile)]
                with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE,
                                      text=True) as server:
                    try:
                        url = server.stdout.readline().strip().split()[-1]
                        port = url.rsplit(':', 1)[1]
                        deadline = time.monotonic() + 10
                        while time.monotonic() < deadline:
                            with urlopen(url + '/api/state', timeout=2) as response:
                                if json.load(response)['serialConnected'] and pidfile.exists():
                                    break
                            time.sleep(.05)
                        else:
                            self.fail('QEMU did not attach the serial socket')
                        pid = int(pidfile.read_text())
                        os.kill(pid, 0)
                    finally:
                        server.terminate()
                        server.wait(timeout=8)
                    self.assertEqual(server.returncode, 0)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)


if __name__ == '__main__':
    unittest.main()
