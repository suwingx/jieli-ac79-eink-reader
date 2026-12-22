"""M1: build our own 16x16 1-bit CJK font and typeset sample pages.

Font file layout (little endian, our own format - nothing vendor specific):

    0x00  "F16B"                       magic
    0x04  u16 width, u16 height        16, 16
    0x08  u32 glyph_count
    0x0C  u32 bitmap_offset
    0x10  u32 cmap_offset
    0x14  u32 cmap_count
    0x18  u32 flags                    bit0: ASCII advances 8 px
    0x1C  u32 reserved

    cmap    : cmap_count * u32 codepoints, ascending; index == glyph index
    bitmaps : glyph_count * 32 bytes, 16 rows x 2 bytes, MSB first, 1 = black
"""
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFont

# Source TTF/TTC and output directory. Override with AC79_FONT_TTF / AC79_FONT_OUT.
FONT_PATH = os.environ.get('AC79_FONT_TTF') or r'C:\Windows\Fonts\simsun.ttc'
OUT_DIR = os.environ.get('AC79_FONT_OUT') or os.path.join(os.getcwd(), 'font_out')
os.makedirs(OUT_DIR, exist_ok=True)
CELL = 16
ROW_BYTES = CELL // 8
GLYPH_BYTES = ROW_BYTES * CELL


def gb2312_chars():
    out = []
    for hi in range(0xA1, 0xF8):
        for lo in range(0xA1, 0xFF):
            b = bytes([hi, lo])
            try:
                ch = b.decode('gb2312')
            except UnicodeDecodeError:
                continue
            out.append(ch)
    return out


def glyph_bitmap(font, ch):
    img = Image.new('1', (CELL, CELL), 1)          # 1 = white
    ImageDraw.Draw(img).text((0, 0), ch, font=font, fill=0)
    return img


def to_bytes(img):
    px = img.load()
    out = bytearray()
    for y in range(CELL):
        row = 0
        for x in range(CELL):
            if px[x, y] == 0:                     # black
                row |= 0x8000 >> x
        # MSB-first, byte0 = left 8 pixels (matches fb.h / blit / the panel path).
        # bit15 is the leftmost pixel, so the high byte must come first.
        out += struct.pack('>H', row)
    return bytes(out)


def extra_chars():
    """GB2312 alone is not enough for real text: it lacks U+2014 (the em dash
    modern editors use), 「」『』 and the fullwidth block. Pull those ranges in
    too - they cost ~9 KB and remove a whole class of tofu."""
    out = set()
    for lo, hi in ((0x2000, 0x206F),      # general punctuation: dashes, quotes
                   (0x3000, 0x303F),      # CJK symbols and punctuation
                   (0xFF01, 0xFF5E)):     # fullwidth forms
        for cp in range(lo, hi + 1):
            out.add(chr(cp))
    out.update('\u25a1\u00b7\u2192\u2190\u25b2\u25bc')
    return out


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    font = ImageFont.truetype(FONT_PATH, CELL)

    chars = set()
    for c in range(0x20, 0x7F):
        chars.add(chr(c))
    chars.update(gb2312_chars())
    chars.update(extra_chars())

    fallback = '\u25a1'                            # □
    chars.add(fallback)
    ordered = sorted(chars, key=ord)

    bitmaps = bytearray()
    for ch in ordered:
        bitmaps += to_bytes(glyph_bitmap(font, ch))

    cmap = b''.join(struct.pack('<I', ord(c)) for c in ordered)

    head_len = 0x20
    cmap_off = head_len
    bmp_off = cmap_off + len(cmap)
    adv_off = bmp_off + len(bitmaps)

    # per-glyph advance in pixels: CJK/fullwidth 16, ASCII measured + 1 px gap
    adv = bytearray()
    for ch in ordered:
        cp = ord(ch)
        if cp == 0x20:
            adv.append(4)
        elif cp < 0x7F:
            img = glyph_bitmap(font, ch)
            px = img.load()
            xs = [x for y in range(CELL) for x in range(CELL) if px[x, y] == 0]
            w = (max(xs) + 1) if xs else 0
            adv.append(max(4, min(CELL, w + 1)))
        else:
            adv.append(CELL)

    head = b'F16B' + struct.pack('<HHIIIIII', CELL, CELL, len(ordered),
                                 bmp_off, cmap_off, len(ordered), adv_off, 0)
    data = head + cmap + bytes(bitmaps) + bytes(adv)
    out = os.path.join(OUT_DIR, 'font16.bin')
    open(out, 'wb').write(data)

    # ---- coverage report ----
    gb = gb2312_chars()
    l1 = [c for c in gb if 0xB0A1 <= (c.encode('gb2312')[0] * 256 +
                                     c.encode('gb2312')[1]) <= 0xD7FE]
    covered = set(ordered)
    missing = [c for c in gb if c not in covered]
    lines = []
    lines.append('font16.bin  %d bytes' % len(data))
    lines.append('  glyphs   : %d  (%d bytes each)' % (len(ordered), GLYPH_BYTES))
    lines.append('  cmap     : %d entries (%d bytes)' % (len(ordered), len(cmap)))
    lines.append('  GB2312   : %d chars, missing %d' % (len(gb), len(missing)))
    lines.append('  level 1  : %d' % len(l1))
    lines.append('  ASCII    : 95')
    if missing:
        lines.append('  missing  : %s' % ''.join(missing[:64]))
    open(os.path.join(OUT_DIR, 'coverage.txt'), 'w', encoding='utf-8').write('\n'.join(lines))
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
