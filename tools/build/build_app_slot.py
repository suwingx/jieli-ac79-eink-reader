#!/usr/bin/env python3
"""Rebuild the app slot area (table + payload + cfg) with correct CRCs.

Slot format, all verified against 43 historical images:

    area = 0x120 + len(payload) + len(cfg)
    entry layout (32 B): [crc16(entry[2:])][crc16(content)][off][size][attr+pad][name]
      app_area_head  content crc = crc16(descrambled area[0x20 : area])
      app.lz4        content crc = crc16(descrambled payload)
      cfg_tool.bin   content crc = crc16(descrambled cfg bytes)
    scramble: per 32-byte block, key = chipkey ^ ((addr - 0x6020) >> 2), stream poly 0x1021

Self-test: rebuilding from the *stock* payload and cfg must reproduce the stock
area byte for byte, including every CRC field. If that passes, the format
understanding is exact and any payload can be installed.

usage:
    python m4/build_app_slot.py --payload X.lz4 --app X.bin --base IMG --out-dir D
    python m4/build_app_slot.py --selftest
"""
import argparse
import hashlib
import json
import os
import struct

import crcmod
import lz4.block

crc16 = crcmod.mkCrcFun(0x11021, initCrc=0, rev=False)

CHIPKEY = 0xF181
TABLE = 0x6020
DIR_HEAD = 0x6000
ENTRY = 32
LZ4_HINT = 0x4000
# Base image to patch (a 16 MB full-flash dump of YOUR device). There is no
# sensible default - pass --base or set AC79_STOCK.
STOCK = os.environ.get('AC79_STOCK', '')


def sfc(data, rel0):
    """Scramble/descramble (symmetric)."""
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


def desc_entry(img, idx):
    off = TABLE + idx * ENTRY
    e = sfc(img[off:off + ENTRY], off - TABLE)
    if crc16(e[2:]) != struct.unpack_from('<H', e, 0)[0]:
        raise SystemExit('entry %d CRC bad' % idx)
    return e


def finish_entry(e):
    e = bytearray(e)
    struct.pack_into('<H', e, 0, crc16(bytes(e[2:])))
    return bytes(e)


def area_desc(img):
    """Descramble the whole area in one go.

    The keystream is phase-aligned to 32-byte blocks starting at 0x6020, so any
    slice must be taken from a descramble that started there; starting the same
    stream at an unaligned offset (e.g. a cfg at 0x131d38) yields wrong bytes for
    the first partial block.
    """
    ah = desc_entry(img, 0)
    area = struct.unpack_from('<I', ah, 8)[0]
    return bytearray(sfc(img[TABLE:TABLE + area], 0)), area


def build_area_keep_layout(base, payload, verbose=True):
    """Replace only the payload bytes; keep area size and cfg position as they are.

    Everything else in the area (including the stale tail of the previous payload)
    stays byte-identical, and the area CRC is recomputed over whatever is there.
    This keeps the image maximally close to the known-good base.
    """
    img = bytearray(base)
    desc, area = area_desc(img)
    ah = desc_entry(img, 0)
    lz = desc_entry(img, 1)
    payload_off = struct.unpack_from('<I', lz, 4)[0]
    if payload_off + len(payload) > area:
        raise SystemExit('payload does not fit: %#x + %d > area %#x'
                         % (payload_off, len(payload), area))
    desc[payload_off:payload_off + len(payload)] = payload

    lz_new = bytearray(lz)
    struct.pack_into('<H', lz_new, 2, crc16(payload))
    struct.pack_into('<I', lz_new, 8, len(payload))
    lz_new = finish_entry(lz_new)
    desc[ENTRY:2 * ENTRY] = lz_new

    ah_new = bytearray(ah)
    struct.pack_into('<H', ah_new, 2, crc16(bytes(desc[ENTRY:area])))
    ah_new = finish_entry(ah_new)
    desc[0:ENTRY] = ah_new

    img[TABLE:TABLE + area] = sfc(bytes(desc), 0)
    if verbose:
        print('  keep layout: area %#x, payload %d at %#x, cfg untouched' % (area, len(payload), payload_off))
    return TABLE, bytes(img[TABLE:TABLE + area]), img


def build_area(base, payload, cfg, verbose=True):
    """Return (span_addr, span_bytes, image_after) for the rebuilt slot."""
    img = bytearray(base)
    ah = desc_entry(img, 0)
    lz = desc_entry(img, 1)
    cf = desc_entry(img, 2)

    cfg_len = struct.unpack_from('<I', cf, 8)[0]
    if len(cfg) != cfg_len:
        raise SystemExit('cfg is %d bytes, slot expects %d' % (len(cfg), cfg_len))
    payload_off = struct.unpack_from('<I', lz, 4)[0]

    area = payload_off + len(payload) + cfg_len
    cfg_off = payload_off + len(payload)

    desc = bytearray(area)
    desc[0:ENTRY] = b'\x00' * ENTRY                      # area_head, crc filled later
    desc[ENTRY:2 * ENTRY] = lz                            # app.lz4 entry
    desc[2 * ENTRY:3 * ENTRY] = cf                        # cfg entry
    pad_start, pad_end = 3 * ENTRY, payload_off
    desc[pad_start:pad_end] = sfc(img[TABLE + pad_start:TABLE + pad_end], pad_start)
    desc[payload_off:cfg_off] = payload
    desc[cfg_off:area] = cfg

    # app.lz4 entry: content crc + size
    lz_new = bytearray(lz)
    struct.pack_into('<H', lz_new, 2, crc16(payload))
    struct.pack_into('<I', lz_new, 8, len(payload))
    lz_new = finish_entry(lz_new)
    desc[ENTRY:2 * ENTRY] = lz_new

    # cfg entry: new offset (content unchanged)
    cf_new = bytearray(cf)
    struct.pack_into('<I', cf_new, 4, cfg_off)
    cf_new = finish_entry(cf_new)
    desc[2 * ENTRY:3 * ENTRY] = cf_new

    # area_head: size + content crc over descrambled [0x20 : area]
    ah_new = bytearray(ah)
    struct.pack_into('<I', ah_new, 8, area)
    struct.pack_into('<H', ah_new, 2, crc16(bytes(desc[ENTRY:area])))
    ah_new = finish_entry(ah_new)
    desc[0:ENTRY] = ah_new

    # scramble the whole area back into the image
    flash = sfc(bytes(desc), 0)
    img[TABLE:TABLE + area] = flash
    if verbose:
        print('  area %#x  payload %#x  cfg %#x..%#x' % (area, len(payload), cfg_off, cfg_off + cfg_len))
    return TABLE, bytes(img[TABLE:TABLE + area]), img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--payload')
    ap.add_argument('--app')
    ap.add_argument('--base', default=None,
                    help='16 MB base image (or set AC79_STOCK)')
    ap.add_argument('--out-dir',
                    default=os.environ.get('AC79_OUT') or os.path.join(os.getcwd(), 'out'))
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--keep-layout', action='store_true')
    a = ap.parse_args()

    base_path = a.base or STOCK
    if not base_path:
        raise SystemExit('need a base image: pass --base <dump.bin> or set AC79_STOCK')
    if not os.path.isfile(base_path):
        raise SystemExit('base image not found: %s' % base_path)
    a.base = base_path

    stock = open(base_path, 'rb').read()
    if a.selftest:
        lz = desc_entry(stock, 1)
        cf = desc_entry(stock, 2)
        size = struct.unpack_from('<I', lz, 8)[0]
        desc, _area = area_desc(stock)
        cfg_off = struct.unpack_from('<I', cf, 4)[0]
        cfg_len = struct.unpack_from('<I', cf, 8)[0]
        payload = bytes(desc[0x120:0x120 + size])
        cfg = bytes(desc[cfg_off:cfg_off + cfg_len])
        print('self-test: rebuild the stock area from its own payload')
        _, area_bytes, _ = build_area(stock, payload, cfg)
        ref = stock[TABLE:TABLE + len(area_bytes)]
        print('  identical to stock area: %s' % (area_bytes == ref))
        if area_bytes != ref:
            n = sum(1 for i in range(len(ref)) if area_bytes[i] != ref[i])
            print('  differing bytes: %d' % n)
            for i in range(len(ref)):
                if area_bytes[i] != ref[i]:
                    print('  first diff at +%#x' % i)
                    break
            raise SystemExit(1)
        print('  OK: table, CRCs, scramble and payload all reproduce the stock slot')
        return

    if not a.payload or not a.app:
        raise SystemExit('need --payload and --app (or --selftest)')
    app = open(a.app, 'rb').read()
    payload = open(a.payload, 'rb').read()
    hdr = struct.unpack_from('<IIII', payload, 0)
    if hdr[2] != LZ4_HINT or hdr[3] != len(app):
        raise SystemExit('payload header mismatch: %r vs app %d bytes' % (hdr, len(app)))

    base = open(a.base, 'rb').read()
    cf = desc_entry(base, 2)
    cfg_len = struct.unpack_from('<I', cf, 8)[0]
    cfg_off = struct.unpack_from('<I', cf, 4)[0]
    base_desc, _area = area_desc(base)
    cfg = bytes(base_desc[cfg_off:cfg_off + cfg_len])

    print('payload %s (%d B) on base %s' % (a.payload, len(payload), os.path.basename(a.base)))
    if a.keep_layout:
        span_addr, area_bytes, img = build_area_keep_layout(base, payload)
    else:
        span_addr, area_bytes, img = build_area(base, payload, cfg)

    # --- verify by decoding the result the way the bootloader does
    ah = desc_entry(img, 0)
    lz = desc_entry(img, 1)
    area = struct.unpack_from('<I', ah, 8)[0]
    pl = sfc(img[TABLE + 0x120:TABLE + 0x120 + struct.unpack_from('<I', lz, 8)[0]], 0x120)
    ok_pl = crc16(pl) == struct.unpack_from('<H', lz, 2)[0]
    ok_area = crc16(sfc(img[TABLE + ENTRY:TABLE + area], ENTRY)) == struct.unpack_from('<H', ah, 2)[0]
    dec = lz4.block.decompress(pl[16:], uncompressed_size=struct.unpack_from('<I', pl, 12)[0])
    print('  verify: payload crc ok=%s  area crc ok=%s  decode==app.bin %s'
          % (ok_pl, ok_area, dec == app))
    if not (ok_pl and ok_area and dec == app):
        raise SystemExit('verification failed')

    span_end = (TABLE + area + 0xFFF) & ~0xFFF
    # only write what actually changed: unchanged sectors are identical anyway
    changed = [i for i in range(DIR_HEAD, span_end, 0x1000)
               if img[i:i + 0x1000] != base[i:i + 0x1000]]
    if changed:
        span_end = changed[-1] + 0x1000
    patch = bytes(img[DIR_HEAD:span_end])
    os.makedirs(a.out_dir, exist_ok=True)
    pp = os.path.join(a.out_dir, 'slot_patch.bin')
    open(pp, 'wb').write(patch)
    open(os.path.join(a.out_dir, 'full_image.bin'), 'wb').write(img)
    meta = dict(address=DIR_HEAD, length=len(patch),
                patch_sha256=hashlib.sha256(patch).hexdigest(),
                base=a.base, base_sha256=hashlib.sha256(base).hexdigest(),
                area=area, payload_size=len(payload))
    json.dump(meta, open(os.path.join(a.out_dir, 'slot_patch.json'), 'w'), indent=2)
    print('  %d bytes from %#x to %#x -> %s' % (len(patch), DIR_HEAD, span_end, pp))


if __name__ == '__main__':
    main()
