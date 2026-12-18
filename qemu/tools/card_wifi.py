#!/usr/bin/env python3
"""Print the CYW43455 model's access points for the networks a card knows.

Reads wifi.ssid/wifi.key (and wifi2, wifi3) from batocera.conf on the
card's userdata partition with e2fsprogs' debugfs, and prints them in the
model's "aps" format, SSID:channel:rssi:passphrase separated by ';', so
the emulated radio offers the networks the image is set up to join.
Prints nothing when debugfs, the partition or the settings are missing.

With --sync-boot it instead copies those settings into the boot
partition's batocera-boot.conf, which S08connman reads before /userdata is
mounted. Batocera's S65values4boot does the same at every boot, so a card
joins Wi-Fi from its second boot on; a snapshot boot never keeps that copy.

    python3 -I tools/card_wifi.py CARD.img
    python3 -I tools/card_wifi.py --sync-boot CARD.img
"""

import shutil
import struct
import subprocess
import sys

# S65values4boot's Wi-Fi keys
WIFI_KEYS = ('wifi.enabled', 'wifi.ssid', 'wifi.key', 'wifi2.ssid',
             'wifi2.key', 'wifi3.ssid', 'wifi3.key', 'wifi.hidden.ssid',
             'wifi.hidden.key')

DEBUGFS = ('debugfs', '/opt/homebrew/opt/e2fsprogs/sbin/debugfs',
           '/usr/local/opt/e2fsprogs/sbin/debugfs', '/sbin/debugfs')


def partition_offset(card, index):
    """Byte offset of an MBR partition: 0 is boot (FAT), 1 userdata."""
    with open(card, 'rb') as f:
        mbr = f.read(512)
    if mbr[510:512] != b'\x55\xaa':
        return None
    lba = struct.unpack_from('<I', mbr, 446 + 16 * index + 8)[0]
    return lba * 512 if lba else None


def card_settings(card):
    """batocera.conf's key=value settings, or {} if unreadable."""
    debugfs = next((d for d in DEBUGFS if shutil.which(d)), None)
    offset = partition_offset(card, 1)
    if not debugfs or offset is None:
        return {}
    conf = subprocess.run([debugfs, '-R', 'cat /system/batocera.conf',
                           f'{card}?offset={offset}'],
                          capture_output=True, text=True).stdout
    settings = {}
    for line in conf.splitlines():
        key, sep, value = line.strip().partition('=')
        if sep and not key.startswith('#'):
            settings[key] = value
    return settings


def sync_boot(card):
    """batocera-boot.conf takes batocera.conf's Wi-Fi settings."""
    settings = card_settings(card)
    offset = partition_offset(card, 0)
    if not settings or offset is None:
        return
    volume = f'{card}@@{offset}'
    boot = subprocess.check_output(['mtype', '-i', volume,
                                    '::batocera-boot.conf']).decode()
    lines = [line for line in boot.splitlines()
             if line.partition('=')[0].strip() not in WIFI_KEYS]
    lines += [f'{k}={settings[k]}' for k in WIFI_KEYS if settings.get(k)]
    subprocess.run(['mcopy', '-o', '-i', volume, '-', '::batocera-boot.conf'],
                   input=('\n'.join(lines) + '\n').encode(), check=True)


def main():
    if sys.argv[1] == '--sync-boot':
        sync_boot(sys.argv[2])
        return
    settings = card_settings(sys.argv[1])
    aps = []
    for prefix, channel in (('wifi', 11), ('wifi2', 1), ('wifi3', 3)):
        ssid = settings.get(f'{prefix}.ssid', '')
        key = settings.get(f'{prefix}.key', '')
        # The model takes 1-32 byte SSIDs and 8-63 character passphrases
        if not ssid or len(ssid.encode()) > 32 or ':' in ssid or ';' in ssid:
            continue
        if key and not 8 <= len(key) <= 63 or ';' in key:
            continue
        aps.append(f'{ssid}:{channel}:-50:{key}')
    print(';'.join(aps))


if __name__ == '__main__':
    main()
