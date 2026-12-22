#!/usr/bin/env python3
"""Build a flashable 16 MB image that runs the sd_test app instead of the stock app.

Route: keep the stock boot (0x0..0x6000) and the stock app slot's table, replace
only the app.lz4 payload in bank 1. Everything else in the image is the untouched
stock backup, so the SD NAND, the resource pack and the VM config are not involved.

Slot layout (verified in momo-gomoku NOTES.md / build_hybrid_v2.py):
    0x6000  dir head            ENC(key=0xFFFF)
    0x6020  app_area_head       SFC, rel base 0x6020
    0x6040  app.lz4             off = 0x120 (relative), size = len(payload)
    0x6060  cfg_tool.bin
    ...
    0x6140  payload             SFC from rel 0x120
            = 16 byte header + raw LZ4 block stream
              u32 0, u32 0, u32 0x4000, u32 decompressed_size

The script self-verifies: it decodes the produced image exactly the way the
bootloader would (SFC descramble -> header -> LZ4) and requires the result to be
byte-identical to app.bin before it reports success.

usage:
    python m4/build_sdtest_image.py                # build + verify
    python m4/build_sdtest_image.py --base-FOO     # (no flags other than --tag)
"""
import os
import struct
import sys

import crcmod
import lz4.block

crc16 = crcmod.mkCrcFun(0x11021, initCrc=0, rev=False)

BK = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main\backup'
STOCK = os.path.join(BK, 'ace1s_spiflash_16M.bin')
APP_BIN = r'D:\NewProject\jieli-ac79\tmp\sdtest_pkg\app.bin'
OUT = r'D:\NewProject\jieli-ac79\tmp\sdtest_image.bin'
LOG = r'D:\NewProject\jieli-ac79\tmp\sdtest_image_log.txt'

CHIPKEY = 0xF181

DIR_HEAD = 0x6000
TABLE = 0x6020
PAYLOAD = 0x6140
PAYLOAD_OFF_FIELD = 0x120          # app.lz4 entry 'off' value (relative to 0x6020)
ENTRY_APP_AREA = 0
ENTRY_APP_LZ4 = 1
ENTRY_SIZE = 32
LZ4_BLOCK_HINT = 0x4000

lines = []


def p(s=''):
    lines.append(s)
    print(s)


def xor_stream(data, key):
    """Top-level / dir head: JL ENC, keystream seeded with 0xFFFF (poly 0x1021)."""
    b = bytearray(data)
    for i in range(len(b)):
        b[i] ^= key & 0xff
        key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xffff
    return bytes(b)


def sfc(data, rel0):
    """App slot: per 32-byte block, key = chipkey ^ ((addr - 0x6020) >> 2)."""
    b = bytearray(data)
    n = len(b)
    rel, i = rel0, 0
    while i < n:
        key = (CHIPKEY ^ (rel >> 2)) & 0xffff
        blk = min(32 - (rel & 31), n - i)
        for j in range(blk):
            b[i + j] ^= key & 0xff
            key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xffff
        i += blk
        rel += blk
    return bytes(b)


def decode_entry(buf, off):
    e = sfc(buf[off:off + ENTRY_SIZE], off - TABLE)
    if crc16(e[2:]) != struct.unpack_from('<H', e, 0)[0]:
        return None
    return e


def seal_entry(e):
    e = bytearray(e)
    struct.pack_into('<H', e, 0, crc16(bytes(e[2:])))
    return bytes(e)


def build_payload(app):
    """16 byte header + LZ4 block, as the SDK's app.lz4 ships it."""
    body = lz4.block.compress(app, store_size=False)
    head = struct.pack('<IIII', 0, 0, LZ4_BLOCK_HINT, len(app))
    return head + body


def verify(img, app):
    """Decode the finished image the way the bootloader does."""
    raw = sfc(img[PAYLOAD:PAYLOAD + int.from_bytes(
        decode_entry(img, TABLE + ENTRY_APP_LZ4 * ENTRY_SIZE)[8:12], 'little')],
        PAYLOAD - TABLE)
    magic, hint, dlen = struct.unpack_from('<III', raw, 4)
    if hint != LZ4_BLOCK_HINT:
        raise SystemExit('verify: lz4 header hint %#x != %#x' % (hint, LZ4_BLOCK_HINT))
    if dlen != len(app):
        raise SystemExit('verify: header size %#x != app size %#x' % (dlen, len(app)))
    out = lz4.block.decompress(raw[16:], uncompressed_size=dlen)
    if out != app:
        raise SystemExit('verify: decompressed payload differs from app.bin')
    p('verify: payload decodes back to app.bin byte for byte (%d bytes)' % len(out))

    for idx, name in ((ENTRY_APP_AREA, 'app_area_head'), (ENTRY_APP_LZ4, 'app.lz4')):
        e = decode_entry(img, TABLE + idx * ENTRY_SIZE)
        if e is None:
            raise SystemExit('verify: %s entry CRC bad' % name)
        p('verify: %-13s off=%#-8x size=%#-9x crc ok' % (
            name, struct.unpack_from('<I', e, 4)[0], struct.unpack_from('<I', e, 8)[0]))
    dh = xor_stream(img[DIR_HEAD:DIR_HEAD + ENTRY_SIZE], 0xFFFF)
    if crc16(dh[2:]) != struct.unpack_from('<H', dh, 0)[0]:
        raise SystemExit('verify: dir head CRC bad')
    p('verify: dir head      size=%#-9x crc ok' % struct.unpack_from('<I', dh, 8)[0])


def main():
    app = open(APP_BIN, 'rb').read()
    img = bytearray(open(STOCK, 'rb').read())
    p('stock base  : %s (%d bytes)' % (os.path.basename(STOCK), len(img)))
    p('app.bin     : %d bytes' % len(app))

    # --- table before -----------------------------------------------------
    entries = {}
    p('')
    p('=== stock slot table ===')
    for i in range(8):
        e = decode_entry(img, TABLE + i * ENTRY_SIZE)
        if e is None:
            continue
        name = e[16:32].split(b'\0')[0].decode('latin1')
        entries[name] = (i, e)
        p('  %-14s off=%#-8x size=%#-9x' % (
            name, struct.unpack_from('<I', e, 4)[0], struct.unpack_from('<I', e, 8)[0]))

    if 'app_area_head' not in entries or 'app.lz4' not in entries:
        raise SystemExit('stock table is not the expected shape')
    old_lz4_len = struct.unpack_from('<I', entries['app.lz4'][1], 8)[0]
    cfg_off = None
    if 'cfg_tool.bin' in entries:
        cfg_off = struct.unpack_from('<I', entries['cfg_tool.bin'][1], 4)[0]

    # --- payload ----------------------------------------------------------
    payload = build_payload(app)
    p('')
    p('=== build ===')
    p('  new payload : %d bytes (was %d)' % (len(payload), old_lz4_len))
    if cfg_off is not None and PAYLOAD_OFF_FIELD + len(payload) > cfg_off:
        raise SystemExit('payload would run into cfg_tool.bin at %#x' % cfg_off)

    plate = sfc(payload, PAYLOAD - TABLE)      # scramble into the slot
    img[PAYLOAD:PAYLOAD + len(plate)] = plate

    # --- entries ----------------------------------------------------------
    # Minimal edit on purpose: only app.lz4's length changes. app_area_head
    # (size = payload + 0x120 + cfg_tool.bin) and the dir head (size = whole app
    # dir incl. the resource pack, off = resource pointer) keep their stock
    # values, so every flash-side offset the bootloader already uses stays valid.
    area_len = PAYLOAD_OFF_FIELD + len(payload)

    e = bytearray(entries['app.lz4'][1])
    struct.pack_into('<I', e, 8, len(payload))
    img[TABLE + entries['app.lz4'][0] * ENTRY_SIZE:
        TABLE + entries['app.lz4'][0] * ENTRY_SIZE + ENTRY_SIZE] = sfc(seal_entry(e), entries['app.lz4'][0] * ENTRY_SIZE)

    p('  app.lz4 size -> %#x (app_area_head / dir head left at stock values)' % len(payload))

    # --- stale tail: leave it, the loader reads by size -------------------
    p('  kept stale tail %#x..%#x untouched' % (PAYLOAD + len(plate), PAYLOAD + old_lz4_len))

    # --- verify -----------------------------------------------------------
    p('')
    p('=== verify ===')
    verify(img, app)

    # nothing else may move: only the payload span and the app.lz4 entry may differ
    stock = open(STOCK, 'rb').read()
    ent0 = TABLE + entries['app.lz4'][0] * ENTRY_SIZE
    changed = [i for i in range(0, len(img), 4096) if img[i:i + 4096] != stock[i:i + 4096]]
    allowed = set()
    for a in range(PAYLOAD & ~4095, ((PAYLOAD + len(plate)) + 4095) & ~4095, 4096):
        allowed.add(a)
    allowed.add(ent0 & ~4095)
    stray = [hex(a) for a in changed if a not in allowed]
    p('  changed 4K pages: %s' % ', '.join(hex(a) for a in changed))
    if stray:
        raise SystemExit('verify: unexpected changes at %s' % ', '.join(stray))
    p('  only the payload span and the app.lz4 table entry differ from stock')

    open(OUT, 'wb').write(img)
    p('')
    p('wrote %s (%d bytes)' % (OUT, len(img)))
    open(LOG, 'w', encoding='utf-8').write('\n'.join(lines))


if __name__ == '__main__':
    main()