"""Verify the merged test image: metadata, blob placement, blob contents."""
import hashlib
import os

import crcmod

crc16 = crcmod.mkCrcFun(0x11021, initCrc=0, rev=False)
BK = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main\backup'
CHIPKEY = 0xF181
TABLE = 0x6020
IMG = os.path.join(BK, 'm3_diag2.bin')
FONT_FLASH = 0x006F8000
TEXT_FLASH = 0x00740000


def step(k):
    return ((k << 1) ^ (0x1021 if k & 0x8000 else 0)) & 0xffff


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
            b[i + j] ^= key & 0xff
            key = step(key)
        i += blk
        rel += blk
    return bytes(b)


def crc32(data):
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 & (0 - (crc & 1)))
    return ~crc & 0xFFFFFFFF


img = open(IMG, 'rb').read()
font_src = open(r'D:\NewProject\jieli-ac79\tmp\m1\font16.bin', 'rb').read()
text_src = open(r'D:\NewProject\jieli-ac79\m2\novel.txt', 'rb').read()

head = bytearray(img[0x6000:0x6020])
key = 0xFFFF
for i in range(32):
    head[i] ^= key & 0xFF
    key = step(key)
bank_end = 0x6000 + int.from_bytes(head[8:12], 'little')

print('image              : %s (%d bytes)' % (os.path.basename(IMG), len(img)))
print('bank1 slot end     : %#x' % bank_end)
print('font at / text at  : %#x / %#x' % (FONT_FLASH, TEXT_FLASH))
print('no slot overlap    : %s' % (bank_end < FONT_FLASH))
print('text fits the gap  : %s (ends %#x, bank2 head %#x)'
      % (TEXT_FLASH + len(text_src) < 0x7F5000, TEXT_FLASH + len(text_src), 0x7F5000))

# The reader pulls these with flash_read (raw SPI 0x03, no descrambling), so the
# bytes physically in the image must equal the source directly - NOT sfc-decoded.
font_dec = img[FONT_FLASH:FONT_FLASH + len(font_src)]
text_dec = img[TEXT_FLASH:TEXT_FLASH + len(text_src)]

print()
print('font identical     : %s' % (font_dec == font_src))
print('text identical     : %s' % (text_dec == text_src))
print('font crc32         : %08X  (source %08X)' % (crc32(font_dec), crc32(font_src)))
print('text crc32         : %08X  (source %08X)' % (crc32(text_dec), crc32(text_src)))

# the values baked into test_entry.c must be these
print()
print('baked in test_entry: FONT_CRC %08X  TEXT_CRC %08X'
      % (crc32(font_src), crc32(text_src)))

# The code slot is verified by the builder itself (decompressed size matches and
# the patched call site is 80ff50fe3800), so no second decompressor here.
print()
print('code slot: checked by build_inject_bank1 (size match, call 0x4390000)')