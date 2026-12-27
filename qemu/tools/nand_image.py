#!/usr/bin/env python3
"""Lay a Rockchip SPI NAND firmware out as the W25N02KV of -M gbc-rk3506-aio.

    nand_image.py FIRMWARE OUT

FIRMWARE is a directory with what Rockchip's flash tools take: the loader
MiniLoaderAll.bin, parameter.txt with the partitions, and PARTITION.img for
each of them. OUT gets every page of the flash followed by its spare bytes,
for -drive if=mtd,format=raw,file=OUT.

The layout is Rockchip's (Rockchip_Developer_Guide_Linux_Flash_Open_Source,
"PC Tools For Downloading"): the GPT in block 0, copies of the ID block in
blocks 1 to 7, the backup GPT below the four blocks at the end that the bad
block table keeps.
"""

import pathlib
import re
import struct
import sys
import uuid
import zlib

SECTOR = 512
PAGE, SPARE, PAGES, BLOCKS = 2048, 128, 64, 2048
BLOCK = PAGE * PAGES
IDB_BLOCKS = range(1, 8)
BBT_BLOCKS = 4
LAST_SECTOR = (BLOCKS - BBT_BLOCKS) * BLOCK // SECTOR - 1
GPT_ENTRIES = 128
GPT_SECTORS = GPT_ENTRIES * 128 // SECTOR       # of the entries

# The loader's key, as in U-Boot's tools/rkcommon.c
RC4_KEY = bytes([124, 78, 3, 4, 85, 5, 9, 7,
                 45, 44, 123, 56, 23, 13, 23, 17])


def rc4_stream(length):
    s, j = list(range(256)), 0
    for i in range(256):
        j = (j + s[i] + RC4_KEY[i % 16]) & 255
        s[i], s[j] = s[j], s[i]
    out, i, j = bytearray(), 0, 0
    for _ in range(length):
        i = (i + 1) & 255
        j = (j + s[i]) & 255
        s[i], s[j] = s[j], s[i]
        out.append(s[(s[i] + s[j]) & 255])
    return bytes(out)


def id_block(loader):
    """The boot ROM's header and images, which the loader has encrypted."""
    data = loader.read_bytes()
    if data[:4] != b"LDR ":
        raise SystemExit(f"{loader}: not a Rockchip loader")
    count, offset, size = struct.unpack_from("<BIB", data, 37)
    entries = {}
    for i in range(count):
        _, _, name, start, length, _ = struct.unpack_from(
            "<BI40sIII", data, offset + i * size)
        name = name.decode("utf-16le").split("\0")[0]
        entries[name] = data[start:start + length]
    block = b"".join(entries[n] for n in
                     ("FlashHead", "FlashData", "FlashBoot"))
    key = rc4_stream(SECTOR) * (len(block) // SECTOR + 1)
    return bytes(a ^ b for a, b in zip(block, key))


def partitions(parameter):
    """(name, first sector, sectors or None for the rest, GUID)"""
    text = parameter.read_text()
    guids = dict(re.findall(r"^uuid:(\w+)=(\S+)", text, re.M))
    table = re.search(r"mtdparts=[^:]*:(\S+)", text).group(1)
    return [(name, int(start, 16), None if size == "-" else int(size, 16),
             uuid.UUID(guids[name]) if name in guids else
             uuid.uuid5(uuid.NAMESPACE_OID, name))
            for size, start, name in
            re.findall(r"(-|0x\w+)@(0x\w+)\((\w+)", table)]


def gpt(parts):
    """The primary table with its MBR, and the backup"""
    linux = uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4")
    last = LAST_SECTOR - GPT_SECTORS - 1
    entries = b"".join(
        linux.bytes_le + guid.bytes_le +
        struct.pack("<QQQ", start, start + size - 1 if size else last, 0) +
        name.encode("utf-16le").ljust(72, b"\0")
        for name, start, size, guid in parts).ljust(GPT_ENTRIES * 128, b"\0")

    def header(lba, other, table):
        fields = (0x10000, 92, 0, 0, lba, other, GPT_SECTORS + 2, last,
                  uuid.uuid5(uuid.NAMESPACE_OID, "gbc-rk3506-aio").bytes_le,
                  table, GPT_ENTRIES, 128, zlib.crc32(entries))
        raw = struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", *fields)
        crc = struct.pack("<I", zlib.crc32(raw))
        return (raw[:16] + crc + raw[20:]).ljust(SECTOR, b"\0")

    mbr = bytearray(SECTOR)
    mbr[446:462] = struct.pack("<8BII", 0, 0, 2, 0, 0xee, 0xff, 0xff, 0xff, 1,
                               LAST_SECTOR)
    mbr[510:] = b"\x55\xaa"
    return (bytes(mbr) + header(1, LAST_SECTOR, 2) + entries,
            entries + header(LAST_SECTOR, 1, LAST_SECTOR - GPT_SECTORS))


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    firmware = pathlib.Path(sys.argv[1])
    flash = bytearray(b"\xff") * (BLOCKS * BLOCK)

    def put(sector, data, end=LAST_SECTOR + 1):
        if sector * SECTOR + len(data) > end * SECTOR:
            raise SystemExit(f"no room for {len(data)} bytes at {sector:#x}")
        flash[sector * SECTOR:sector * SECTOR + len(data)] = data

    parts = partitions(firmware / "parameter.txt")
    primary, backup = gpt(parts)
    put(0, primary)
    put(LAST_SECTOR - GPT_SECTORS, backup)
    idb = id_block(firmware / "MiniLoaderAll.bin")
    step = -(-len(idb) // BLOCK)
    for block in IDB_BLOCKS[:len(IDB_BLOCKS) // step * step:step]:
        put(block * BLOCK // SECTOR, idb)
    for name, start, size, _ in parts:
        image = firmware / f"{name}.img"
        if image.exists():
            put(start, image.read_bytes(),
                start + size if size else LAST_SECTOR - GPT_SECTORS)

    with open(sys.argv[2], "wb") as out:
        view, spare = memoryview(flash), b"\xff" * SPARE
        for page in range(0, len(flash), PAGE):
            out.write(view[page:page + PAGE])
            out.write(spare)


if __name__ == "__main__":
    main()
