"""Boot the UART review copy of a rebuilt card; never start Sway from the test.

GBC_SESSION_SD=.state/session/aux.img python3 -I tests/test_session.py
"""
import os
from pathlib import Path
import selectors
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv('GBC_SESSION_SD'), 'needs a rebuilt review card')
class SessionBoot(unittest.TestCase):
    def test_s31(self):
        card = Path(os.environ['GBC_SESSION_SD']).resolve(strict=True)
        trace = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'gpu.trace'
        args = ['qemu-src/build/qemu-system-aarch64', '-M', 'gbc-cm4-aio',
                '-d', 'trace:bcm2711_v3d_binned,trace:bcm2711_v3d_rendered', '-D', trace,
                '-snapshot', '-display', 'none', '-monitor', 'none',
                '-serial', 'null', '-serial', 'stdio',
                '-drive', 'if=mtd,format=raw,file=.state/pieeprom.bin',
                '-drive', f'if=sd,format=raw,file={card}']
        with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as vm, selectors.DefaultSelector() as sel:
            sel.register(vm.stdout, selectors.EVENT_READ)

            def expect(marker, timeout):
                deadline = time.monotonic() + timeout
                text = b''
                while sel.select(max(0, deadline - time.monotonic())):
                    data = os.read(vm.stdout.fileno(), 8192)
                    if not data:
                        break
                    text = (text + data)[-32768:]
                    if b'S31emulationstation: Permission denied' in text:
                        self.fail('S31emulationstation: Permission denied')
                    if marker in text:
                        return text
                self.fail(f'No {marker!r}: {text[-1200:]!r}')

            try:
                boot = expect(b'[root@BATOCERA /userdata/system]#', 600)
                self.assertNotIn(b'skipping surface info', boot)
                self.assertNotIn(b'XDG_RUNTIME_DIR is invalid', boot)
                self.assertNotIn(b'Exception: Bluetooth adapter not found', boot)
                vm.stdin.write(b"grep -Ex '[0-9]+[.][0-9]+[.][0-9]+' "
                               b"/var/run/vulkaninfo.version; printf 'S55:%d\\n' $?\r")
                vm.stdin.flush()
                reply = expect(b'[root@BATOCERA /userdata/system]#', 30)
                self.assertIn(b'S55:0', reply, reply)
                # S31 backgrounds sway-launch. Login may precede socket creation.
                vm.stdin.write(b'for i in $(seq 1 60); do test -S /var/run/wayland-1 '
                               b'&& break; sleep 1; done\r')
                vm.stdin.flush()
                expect(b'[root@BATOCERA /userdata/system]#', 100)
                vm.stdin.write(b'kill -0 "$(cat /var/run/bluetooth-agent.pid)" && '
                               b'grep -Eq "Waiting for a Bluetooth adapter|signals set" '
                               b"/var/log/bluetooth-agent.log; printf 'BT:%d\\n' $?\r")
                vm.stdin.flush()
                reply = expect(b'[root@BATOCERA /userdata/system]#', 30)
                self.assertIn(b'BT:0', reply, reply)
                # Look at the running compositor, not just the installed files.
                # Split the sentinel so the tty echo cannot satisfy expect().
                checks = [
                    'test -x /etc/init.d/S31emulationstation',
                    'pid=$(pidof sway)',
                    'test -S /var/run/wayland-1',
                    'tr "\\000" "\\n" < /proc/$pid/environ | grep -Fx '
                    '"BATOCERA_ES_DISPLAY_ARGS=--resolution 640 576 --screenoffset 37 -90"',
                    "grep -F 'emulationstation ${GAMELAUNCHOPT} --exit-on-reboot-required "
                    "${BATOCERA_ES_DISPLAY_ARGS}' /usr/bin/emulationstation-standalone",
                    'grep -Fx connected /sys/class/drm/card*-DSI-1/status',
                ]
                cmd = ' && '.join(checks) + "; printf 'S31:%s:%d\\n' session $?\r"
                vm.stdin.write(cmd.encode())
                vm.stdin.flush()
                log = expect(b'[root@BATOCERA /userdata/system]#', 30)
                if b'S31:session:0' not in log:
                    vm.stdin.write(b'ls -l /etc/init.d/S31* /var/run/wayland*; '
                                   b'pidof sway; batocera-settings-get system.es.atstartup; '
                                   b'tail -14 /userdata/system/logs/sway.log; '
                                   b'grep S31 /var/run/boot.log; '
                                   b'cat /sys/class/drm/card*-DSI-1/status; '
                                   b'ps -ef | grep -E "sway|emulationstation"\r')
                    vm.stdin.flush()
                    info = expect(b'[root@BATOCERA /userdata/system]#', 30)
                    self.fail((log + info).decode(errors='replace'))
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    gpu = trace.read_text()
                    if 'bcm2711_v3d_rendered stored 144 tiles' in gpu:
                        break
                    time.sleep(.5)
                else:
                    self.fail('No 720x720 modeset render: ' + gpu[-500:])
                self.assertIn('bcm2711_v3d_binned tiles 144 triangles 2', gpu)
                # Require the executable, not its similarly named shell wrapper.
                vm.stdin.write(b'for i in $(seq 1 90); do pid=$(pidof emulationstation) '
                               b'&& break; sleep 1; done; '
                               b'tr "\\000" " " < /proc/$pid/cmdline | '
                               b'grep -F -- "--resolution 640 576 --screenoffset 37 -90"; '
                               b"printf 'ES:%s:%d\\n' launched $?\r")
                vm.stdin.flush()
                reply = expect(b'[root@BATOCERA /userdata/system]#', 160)
                self.assertIn(b'ES:launched:0', reply, reply[-1000:])
            finally:
                vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vm.kill()


if __name__ == '__main__':
    unittest.main()
