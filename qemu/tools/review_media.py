#!/usr/bin/env python3
"""Prepare separate UART-enabled copies for the CM4 review session."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def prepare(state):
    card = state / 'sd.img'
    rom = (state / 'pieeprom.bin').read_bytes()
    if rom.count(b'BOOT_UART=0') != 1:
        raise ValueError('Expected one BOOT_UART=0 in the pinned EEPROM')
    with card.open('rb') as f:
        mbr = f.read(512)
    if mbr[510:] != b'\x55\xaa' or mbr[450] not in (11, 12):
        raise ValueError('Expected a FAT32 first partition on the Batocera card')
    offset = struct.unpack_from('<I', mbr, 454)[0] * 512
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        image = Path(tmp) / 'aux.img'
        options = ['-c'] if sys.platform == 'darwin' else ['--reflink=auto', '--sparse=always']
        subprocess.run(['cp', *options, card, image], check=True)
        volume = f'{image}@@{offset}'
        for filename in ('::config.txt', '::cmdline.txt'):
            data = subprocess.check_output(['mtype', '-i', volume, filename])
            if filename == '::config.txt':
                data = b'uart_2ndstage=1\nenable_uart=1\n' + data
            else:
                old = b'console=tty3 loglevel=3'
                if data.count(old) != 1:
                    raise ValueError('Unexpected Batocera console settings')
                # PL011 is Bluetooth's UART: early output goes to the mini UART
                data = data.replace(old, b'console=tty3 console=ttyS0,115200 '
                                    b'earlycon=uart8250,mmio32,0xfe215040 '
                                    b'loglevel=7')
            subprocess.run(['mcopy', '-o', '-i', volume, '-', filename], input=data, check=True)
        # As after a first boot: S08connman finds the card's Wi-Fi settings
        subprocess.run([sys.executable, '-I', str(Path(__file__).with_name('card_wifi.py')),
                        '--sync-boot', str(image)], check=True)
        diag = Path(tmp) / 'diagnostic.bin'
        diag.write_bytes(rom.replace(b'BOOT_UART=0', b'BOOT_UART=1'))
        for path in (diag, image):
            os.replace(path, state / path.name)


if __name__ == '__main__':
    prepare(Path(os.environ.get('GBC_STATE_DIR') or Path(__file__).resolve().parents[1] / '.state'))
