#!/usr/bin/env python3
"""Boot a disposable review card once and retain only its initialized disk."""
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def prime(state):
    source = state / 'aux.img'
    target = state / 'initialized.img'
    if target.exists():
        raise FileExistsError(f'{target} already exists; use a separate review directory')
    flags = ['-c'] if sys.platform == 'darwin' else ['--reflink=auto', '--sparse=always']
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        disk = Path(tmp) / 'first-boot.img'
        subprocess.run(['cp', *flags, source, disk], check=True)
        disk.chmod(0o600)
        args = [ROOT / 'qemu-src/build/qemu-system-aarch64', '-M', 'gbc-rpi-cm4-aio',
                '-display', 'none', '-monitor', 'none', '-no-shutdown',
                '-serial', 'null', '-serial', 'stdio',
                '-drive', f'if=mtd,format=raw,snapshot=on,file={state}/diagnostic.bin',
                '-drive', f'if=sd,format=raw,file={disk}']
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as vm, \
                selectors.DefaultSelector() as sel:
            try:
                sel.register(vm.stdout, selectors.EVENT_READ)
                # Batocera 44 grows userdata to the card on first boot
                deadline = time.monotonic() + 1800
                sent = False
                text = b''
                while time.monotonic() < deadline and sel.select(max(0, deadline - time.monotonic())):
                    data = os.read(vm.stdout.fileno(), 8192)
                    if not data:
                        break
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
                    text = (text + data)[-4096:]
                    if not sent and re.search(rb'\[root@BATOCERA [^\]]*\]# ', text):
                        # The card is a clone. Freeze ext4 before stopping the VM;
                        # no memory snapshot or host-side filesystem injection.
                        vm.stdin.write(b'test -s /userdata/system/data.version && sync && '
                                       b'fsfreeze -f /userdata && printf "REVIEW:%s\\n" frozen\r')
                        vm.stdin.flush()
                        sent = True
                        text = b''
                    if sent and b'REVIEW:frozen' in text:
                        break
                if b'REVIEW:frozen' not in text or not sent:
                    raise RuntimeError('No initialized, frozen userdata filesystem')
            finally:
                vm.terminate()
                try:
                    vm.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()
                    raise
        if vm.returncode:
            raise subprocess.CalledProcessError(vm.returncode, args)
        os.link(disk, target)


if __name__ == '__main__':
    prime(Path(os.environ.get('GBC_STATE_DIR') or ROOT / '.state').resolve())
