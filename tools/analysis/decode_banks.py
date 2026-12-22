"""Decode both bank directory heads from an image (equivalent to reading them
back, since the flash was verified byte-identical to the image)."""
import os
import sys

import crcmod

crc16 = crcmod.mkCrcFun(0x11021, initCrc=0, rev=False)

BK = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main\backup'
CHIPKEY = 0xF181
BANKS = [('bank1', 0x6000), ('bank2', 0x7F5000)]


def step(k):
    return ((k << 1) ^ (0x1021 if k & 0x8000 else 0)) & 0xffff


def dec_head(raw):
    b = bytearray(raw)
    key = 0xFFFF
    for i in range(len(b)):
        b[i] ^= key & 0xFF
        key = step(key)
    return bytes(b)


def sfc(d, rel0):
    b = bytearray(d)
    n = len(b)
    rel, i = rel0, 0
    while i < n:
        base = rel & ~31
        key = (CHIPKEY ^ (base >> 2)) & 0xffff
        for _ in range(rel - base):
            key = step(key)
        blk = min(32 - (rel - base), n - i)
        for j in range(blk):
            b[i + j] ^= key & 0xFF
            key = step(key)
        i += blk
        rel += blk
    return bytes(b)


def show_image(path):
    img = open(path, 'rb').read()
    print('=== %s ===' % os.path.basename(path))
    print('%-7s %10s %10s %6s %8s %10s  %s' %
          ('bank', 'raw+0x00', 'tag', 'crcOK', 'len', 'slot end', 'name'))
    for name, addr in BANKS:
        raw = img[addr:addr + 0x20]
        h = dec_head(raw)
        tag = int.from_bytes(h[6:8], 'little')
        ln = int.from_bytes(h[8:12], 'little')
        crc = int.from_bytes(h[0:2], 'little')
        ok = crc16(bytes(h[2:32])) == crc
        nm = h[16:32].split(b'\x00')[0]
        nm = ''.join(chr(c) if 32 <= c < 127 else '.' for c in nm)
        print('%-7s %10s %#10x %6s %#8x %#10x  %s' %
              (name, raw[:6].hex(' '), tag, 'yes' if ok else 'NO', ln, addr + ln, nm))
        print('        raw[0:32] = %s' % raw.hex(' '))
        print('        dec[0:32] = %s' % h.hex(' '))
    # which one wins
    t1 = int.from_bytes(dec_head(img[0x6000:0x6020])[6:8], 'little')
    t2 = int.from_bytes(dec_head(img[0x7F5000:0x7F5020])[6:8], 'little')
    print('  selection: tag1=%#06x tag2=%#06x -> boot %s' %
          (t1, t2, 'bank1' if t1 > t2 else 'bank2'))
    print()


def show_table(path):
    img = open(path, 'rb').read()
    print('=== %s: bank1 table ===' % os.path.basename(path))
    for i in range(3):
        off = 0x6020 + i * 32
        e = sfc(img[off:off + 32], (off - 0x6020))
        nm = e[16:32].split(b'\x00')[0].decode('latin1')
        crc = int.from_bytes(e[0:2], 'little')
        print('  [%d] %-14s crc=%s dcrc=%#06x size=%#9x addr=%#x' %
              (i, nm, 'ok' if crc16(bytes(e[2:32])) == crc else 'BAD',
               int.from_bytes(e[2:4], 'little'), int.from_bytes(e[8:12], 'little'),
               int.from_bytes(e[4:8], 'little')))
    print()


for f in ('ace1s_after_update_16M.bin', 'reader_bank1_bss.bin', 'm3_display_test.bin'):
    p = os.path.join(BK, f)
    if os.path.exists(p):
        show_image(p)
show_table(os.path.join(BK, 'm3_display_test.bin'))