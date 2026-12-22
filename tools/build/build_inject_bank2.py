#!/usr/bin/env python3
"""Inject the reader into BANK 2 - the slot the device actually boots.

Observations that drive this design:
  * bank1 @0x6000    app 1,697,960 B  tag 0x003D
  * bank2 @0x7F5000  app 1,708,492 B  tag 0x003E     <- device runs this
  * flashing an injected bank1 changed nothing (stock kept running)
  * flashing a single-bank SDK image left no valid app -> ROM download mode

So bank2 is the live slot. We patch bank2 and LEAVE BANK1 STOCK: if bank2 fails
validation the bootloader still has a pristine app to fall back to.

bank2's decompressed image ends at 0x4000120+0x1A11CC = 0x41A12EC, so the reader
goes at 0x41B0000 and frames at 0x4200000 (both well inside 8 MB SDRAM).
"""
import os
import struct
import subprocess
import sys

import crcmod
crc16 = crcmod.mkCrcFun(0x11021, initCrc=0, rev=False)
import lz4.block

BK = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main\backup'
EXT = os.path.join(BK, 'extracted')
INJ = r'D:\NewProject\jieli-ac79\inject'
TC = r'D:\NewProject\jieli-ac79\jl-tc\pi32\bin'

IMG_BASE = 0x04000120
CODE_ADDR = 0x04380000
FRAME_ADDR = 0x043A0000
CALL_ADDR = 0x040001AA
ORIG_TARGET = 0x04019E3A
HOLD_TENTHS = 1200            # ~12 s window before handing back to stock
CHIPKEY = 0xF181

# Reading position. Four 4 KB sectors at the end of the ring live in the erased
# gap between bank2's slot (ends 0xCCCAF8) and the VM area at 0xFE4000, so they
# belong to neither bank and no stock subsystem writes there.
PROGRESS_ADDR = 0xCCD000
PROGRESS_SLOTS = 4
SAVE_STEP = 4

BANK2_DIR = 0x7F5000
BANK2_TABLE = BANK2_DIR + 0x20


def log_init():
    lines = []
    def p(s=''):
        lines.append(s)
        try:
            print(s)
        except UnicodeEncodeError:
            print(s.encode('gbk', 'replace').decode('gbk', 'replace'))
    return p, lines


def xor_stream(data, key):
    b = bytearray(data)
    for i in range(len(b)):
        b[i] ^= key & 0xff
        key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xffff
    return bytes(b)


def sfc(data, rel0):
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


def encode_call(addr, target):
    return bytes([0x80, 0xFF]) + struct.pack('<I', (target - (addr + 6)) & 0xFFFFFFFF)


def read_bank2_entry(stock, index):
    off = BANK2_TABLE + index * 32
    return bytearray(sfc(stock[off:off + 32], off - BANK2_TABLE))


def compile_reader(page_count, orig_init_addr, hold_tenths, log_p):
    hdr = os.path.join(INJ, 'src', 'pages.h')
    with open(hdr, 'w', encoding='ascii') as f:
        f.write('#ifndef PAGES_H\n#define PAGES_H\n')
        f.write('#define FRAME_BASE 0x%08Xu\n' % FRAME_ADDR)
        f.write('#define PAGE_COUNT %d\n' % page_count)
        f.write('#define ORIG_INIT_ADDR 0x%08Xu\n' % orig_init_addr)
        f.write('#define HOLD_TENTHS %d\n' % hold_tenths)
        f.write('#define BOOT_GATE_TENTHS %d\n' % 30)
        f.write('#define JUMP_PAGES %d\n' % 40)
        f.write('#define PROGRESS_ADDR 0x%08Xu\n' % PROGRESS_ADDR)
        f.write('#define PROGRESS_SLOTS %d\n' % PROGRESS_SLOTS)
        f.write('#define SAVE_STEP %d\n' % SAVE_STEP)
        f.write('#endif\n')

    build_dir = os.path.join(INJ, 'build2')
    os.makedirs(build_dir, exist_ok=True)
    cflags = ['-target', 'pi32v2', '-integrated-as', '-mcpu=r3', '-Oz',
              '-ffreestanding', '-fno-common', '-ffunction-sections',
              '-fdata-sections', '-I' + os.path.join(INJ, 'src'),
              '-isystem', os.path.join(TC, '..', 'pi32v2-include'),
              
              '-DINJECT_NO_WDT=1'] + (['-DMINIMAL_RETURN=1'] if os.environ.get('MINIMAL') else []) + \
              (['-DEXIT_TAIL_ONLY=1'] if os.environ.get('TAILONLY') else []) + \
              (['-DDIAG_OVERLAY=1'] if os.environ.get('DIAG') else []) + ['-w']
    objs = []
    for s in ('reader_main.c', 'epd_ssd1680.c', 'hal_ram.c', 'mini_libc.c', 'flash_wr.c'):
        src = os.path.join(INJ, 'src', s)
        obj = os.path.join(build_dir, s.replace('.c', '.o'))
        r = subprocess.run([os.path.join(TC, 'clang.exe')] + cflags + ['-c', src, '-o', obj],
                           capture_output=True, text=True, errors='replace')
        if r.returncode != 0:
            log_p('COMPILE FAILED %s: %s' % (s, (r.stderr or '')[:500]))
            return None
        objs.append(obj)

    elf = os.path.join(build_dir, 'reader.elf')
    r = subprocess.run([os.path.join(TC, 'pi32v2-ld.exe'), '-T',
                        os.path.join(INJ, 'reader.ld'), '--gc-sections',
                        '-o', elf] + objs,
                       capture_output=True, text=True, errors='replace')
    if r.returncode != 0:
        log_p('LINK FAILED: %s' % ((r.stderr or '')[:500]))
        return None

    sechdr = subprocess.run([os.path.join(TC, 'llvm-objdump.exe'), '-section-headers', elf],
                            capture_output=True, text=True, errors='replace').stdout
    addrs = {}
    for line in sechdr.splitlines():
        f2 = line.split()
        if len(f2) >= 4 and f2[1] in ('.text', '.rodata', '.data'):
            try:
                addrs[f2[1]] = int(f2[3], 16)
            except ValueError:
                pass
    if '.text' not in addrs:
        log_p('cannot parse sections')
        return None
    base = addrs['.text']
    code = bytearray()
    for name in ('.text', '.rodata', '.data'):
        if name not in addrs:
            continue
        rawp = os.path.join(build_dir, 'sec%s.bin' % name)
        subprocess.run([os.path.join(TC, 'llvm-objcopy.exe'), '-O', 'binary',
                        '-j', name, elf, rawp], capture_output=True)
        data = open(rawp, 'rb').read() if os.path.exists(rawp) else b''
        off = addrs[name] - base
        if off > len(code):
            code += bytes(off - len(code))
        code[off:off + len(data)] = data
    log_p('reader code: %d bytes @ %#x (linked base %#x)' % (len(code), CODE_ADDR, base))
    if base != CODE_ADDR:
        log_p('  WARNING base mismatch')
    return bytes(code)


def main():
    p, lines = log_init()
    frames_path = sys.argv[1] if len(sys.argv) > 1 else \
        r'D:\NewProject\comic-test\out_yishou_full\frames.bin'
    page_count = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    out_name = sys.argv[3] if len(sys.argv) > 3 else 'inject_bank2.bin'
    base_path = sys.argv[4] if len(sys.argv) > 4 else os.path.join(BK, 'ace1s_spiflash_16M.bin')

    p('=' * 66)
    p('INJECT INTO BANK 2 (%d pages)' % page_count)
    p('=' * 66)

    frames = open(frames_path, 'rb').read(page_count * 5808)
    p('frames: %d bytes' % len(frames))

    # formula self-check on the untouched stock bank2 before we change anything
    _s = open(os.path.join(BK, 'ace1s_spiflash_16M.bin'), 'rb').read()
    _dh0 = xor_stream(_s[BANK2_DIR:BANK2_DIR + 0x20], 0xFFFF)
    _len0 = int.from_bytes(_dh0[8:12], 'little')
    _ah0 = sfc(_s[BANK2_TABLE:BANK2_TABLE + 32], 0)
    _lz0 = sfc(_s[BANK2_TABLE + 32:BANK2_TABLE + 64], 0x20)
    _cfg_end = None
    for i in range(8):
        _o = BANK2_TABLE + i * 32
        _e = sfc(_s[_o:_o + 32], _o - BANK2_TABLE)
        if crc16(_e[2:32]) != int.from_bytes(_e[0:2], 'little'):
            continue
        if _e[16:32].split(b'\0')[0] == b'cfg_tool.bin':
            _cfg_end = int.from_bytes(_e[4:8], 'little') + int.from_bytes(_e[8:12], 'little')
            break
    _plain0 = sfc(bytes(_s[BANK2_TABLE:BANK2_TABLE + _len0 - 0x20]), 0)
    _lzsz0 = int.from_bytes(_lz0[8:12], 'little')
    _stream0 = sfc(bytes(_s[BANK2_TABLE + 0x120:BANK2_TABLE + 0x120 + _lzsz0]), 0x120)
    p('formula self-check on stock bank2:')
    p('  app.lz4 dcrc   : stored %#06x computed %#06x  %s' %
      (int.from_bytes(_lz0[2:4], 'little'), crc16(_stream0),
       'OK' if int.from_bytes(_lz0[2:4], 'little') == crc16(_stream0) else 'MISMATCH'))
    if _cfg_end:
        p('  app_area_head  : stored %#06x computed %#06x  %s' %
          (int.from_bytes(_ah0[2:4], 'little'), crc16(_plain0[0x20:_cfg_end]),
           'OK' if int.from_bytes(_ah0[2:4], 'little') == crc16(_plain0[0x20:_cfg_end])
           else 'MISMATCH'))
    p()

    # reading-position sectors must be unused in the stock image
    _gap = _s[PROGRESS_ADDR:PROGRESS_ADDR + PROGRESS_SLOTS * 0x1000]
    p('progress sectors %#x..%#x: %s' %
      (PROGRESS_ADDR, PROGRESS_ADDR + PROGRESS_SLOTS * 0x1000,
       'blank (unused)' if _gap == b'\xff' * len(_gap) else 'NOT BLANK - pick another address'))

    # derive the stock init we are displacing, so the reader can still call it
    _app0 = open(os.path.join(EXT, 'bank2_app.bin'), 'rb').read()
    _co = CALL_ADDR - IMG_BASE
    _orig = bytes(_app0[_co:_co + 6])
    if _orig[0:2] != b'\x80\xff':
        p('crt0 call site is not a long call: %s' % _orig.hex())
        return
    ORIG_INIT = (CALL_ADDR + 6 + int.from_bytes(_orig[2:6], 'little')) & 0xFFFFFFFF
    p('displaced stock init at %#x' % ORIG_INIT)

    code = compile_reader(page_count, ORIG_INIT, HOLD_TENTHS, p)
    if code is None:
        return

    # bank2's own decompressed app
    app = open(os.path.join(EXT, 'bank2_app.bin'), 'rb').read()
    p('bank2 app: %d bytes (0x%x)' % (len(app), len(app)))
    p('bank2 app ends at %#x' % (IMG_BASE + len(app)))
    if IMG_BASE + len(app) > CODE_ADDR:
        p('ERROR: app overlaps CODE_ADDR')
        return
    p('code slot %#x, frames slot %#x' % (CODE_ADDR, FRAME_ADDR))

    img = bytearray(app)
    code_off = CODE_ADDR - IMG_BASE
    frame_off = FRAME_ADDR - IMG_BASE

    if len(img) < code_off:
        img += b'\x00' * (code_off - len(img))
    img[code_off:code_off + len(code)] = code
    if len(img) < frame_off:
        img += b'\x00' * (frame_off - len(img))
    img[frame_off:frame_off + len(frames)] = frames
    p('decompressed image: %d bytes (%.2f MB)' % (len(img), len(img) / 1048576))

    # patch the call - derive the original target from the image itself, since
    # bank2 is a different build and app_main sits at a different address
    call_off = CALL_ADDR - IMG_BASE
    orig = bytes(img[call_off:call_off + 6])
    if orig[0:2] != b'\x80\xff':
        p('PATCH SITE MISMATCH: %s is not a long call' % orig.hex())
        return
    orig_rel = int.from_bytes(orig[2:6], 'little')
    orig_target = (CALL_ADDR + 6 + orig_rel) & 0xFFFFFFFF
    p('patch site holds call %#x' % orig_target)
    new_call = encode_call(CALL_ADDR, CODE_ADDR)
    img[call_off:call_off + 6] = new_call
    p('patched call: %s -> %s (target %#x)' % (orig.hex(), new_call.hex(), CODE_ADDR))

    # compress
    stream = struct.pack('<IIII', 0, 0, 0x4000, len(img)) + \
             lz4.block.compress(bytes(img), store_size=False, mode='high_compression')
    p('compressed: %d bytes (%.2f MB)' % (len(stream), len(stream) / 1048576))

    # patch bank2 in a stock flash image
    stock = bytearray(open(base_path, 'rb').read())
    p('base image: %s' % base_path)
    dh = bytearray(xor_stream(stock[BANK2_DIR:BANK2_DIR + 0x20], 0xFFFF))
    bank2_len = int.from_bytes(dh[8:12], 'little')
    need = 0x120 + len(stream)
    p('bank2 slot %#x, need %#x, fits: %s' % (bank2_len, need, need <= bank2_len))
    if need > bank2_len:
        return

    # dir head: keep everything, update length + header CRC.
    # [2:4]/[4:6] left untouched (formula unknown); they may not be validated.
    dh[8:12] = need.to_bytes(4, 'little')
    dh[6:8] = (0x0040).to_bytes(2, 'little')     # reader bank must outrank bank1 (0x3F)
    dh[0:2] = crc16(bytes(dh[2:32])).to_bytes(2, 'little')
    stock[BANK2_DIR:BANK2_DIR + 0x20] = xor_stream(bytes(dh), 0xFFFF)
    p('dir head updated (length %#x); [2:4]/[4:6] left as-is' % need)

    # app_area_head: size + dcrc over plaintext rel 0x20..cfg end
    ah = read_bank2_entry(stock, 0)
    ah[8:12] = need.to_bytes(4, 'little')
    stock[BANK2_TABLE:BANK2_TABLE + 32] = sfc(bytes(ah), 0)

    # app.lz4: size + dcrc over the plaintext stream
    lz = read_bank2_entry(stock, 1)
    lz[8:12] = len(stream).to_bytes(4, 'little')
    lz[2:4] = crc16(stream).to_bytes(2, 'little')
    lz[0:2] = crc16(bytes(lz[2:32])).to_bytes(2, 'little')      # header CRC last
    stock[BANK2_TABLE + 0x20:BANK2_TABLE + 0x40] = sfc(bytes(lz), 0x20)
    p('app.lz4 dcrc set to %#06x' % crc16(stream))

    # fix app_area_head dcrc now that app.lz4 entry is final
    payload_rel = 0x120
    plain_region = sfc(bytes(stock[BANK2_TABLE:BANK2_TABLE + need - 0x20]), 0) \
        if False else None
    # compute directly: plaintext of table+payload from rel 0x20 to cfg end
    raw_region = bytes(stock[BANK2_TABLE:BANK2_TABLE + need - 0x20])
    plain_region = sfc(raw_region, 0)
    cfg_end = None
    for i in range(8):
        off = BANK2_TABLE + i * 32
        e = sfc(stock[off:off + 32], off - BANK2_TABLE)
        if crc16(e[2:32]) != int.from_bytes(e[0:2], 'little'):
            continue
        if e[16:32].split(b'\0')[0] == b'cfg_tool.bin':
            cfg_end = int.from_bytes(e[4:8], 'little') + int.from_bytes(e[8:12], 'little')
            break
    if cfg_end:
        ah2 = read_bank2_entry(stock, 0)
        ah2[2:4] = crc16(plain_region[0x20:cfg_end]).to_bytes(2, 'little')
        ah2[8:12] = need.to_bytes(4, 'little')
        ah2[0:2] = crc16(bytes(ah2[2:32])).to_bytes(2, 'little')
        stock[BANK2_TABLE:BANK2_TABLE + 32] = sfc(bytes(ah2), 0)
        p('app_area_head dcrc set to %#06x (over rel 0x20..%#x)'
          % (int.from_bytes(ah2[2:4], 'little'), cfg_end))

    # write payload
    payload_abs = BANK2_TABLE + 0x120
    stock[payload_abs:payload_abs + len(stream)] = sfc(stream, 0x120)
    fill = payload_abs + len(stream)
    end = BANK2_DIR + bank2_len
    if end > fill:
        stock[fill:end] = b'\xff' * (end - fill)

    # ALSO keep bank1 stock (already true since we started from the stock backup)

    out = os.path.join(BK, out_name)
    open(out, 'wb').write(stock)
    p('wrote %s' % out)

    # verify
    p()
    p('--- verify ---')
    v = open(out, 'rb').read()
    vdh = xor_stream(v[BANK2_DIR:BANK2_DIR + 0x20], 0xFFFF)
    p('bank2 dir head CRC: %s len=%#x' %
      (crc16(vdh[2:32]) == int.from_bytes(vdh[0:2], 'little'),
       int.from_bytes(vdh[8:12], 'little')))
    for i, label in ((0, 'app_area_head'), (1, 'app.lz4')):
        e = sfc(v[BANK2_TABLE + i * 32:BANK2_TABLE + i * 32 + 32], i * 32)
        p('  %-14s crc=%s dcrc=%#06x size=%#x' %
          (label, crc16(e[2:32]) == int.from_bytes(e[0:2], 'little'),
           int.from_bytes(e[2:4], 'little'), int.from_bytes(e[8:12], 'little')))
    lzsz = int.from_bytes(sfc(v[BANK2_TABLE + 32:BANK2_TABLE + 64], 0x20)[8:12], 'little')
    back = sfc(v[BANK2_TABLE + 0x120:BANK2_TABLE + 0x120 + lzsz], 0x120)
    hdr = [int.from_bytes(back[i:i + 4], 'little') for i in range(0, 16, 4)]
    dec = lz4.block.decompress(back[16:], uncompressed_size=hdr[3])
    p('  decompressed %d bytes, matches built: %s' % (len(dec), dec == bytes(img)))
    p('  call at site: %s' % dec[call_off:call_off + 6].hex())
    p('  bank1 untouched: %s' % (v[0x6000:0x6000 + 0x100] ==
                                 stock_orig[0x6000:0x6000 + 0x100]
                                 if (stock_orig := open(os.path.join(BK, 'ace1s_spiflash_16M.bin'), 'rb').read()) else False))

    open(os.path.join(EXT, 'inject_bank2_log.txt'), 'w', encoding='utf-8').write('\n'.join(lines))


if __name__ == '__main__':
    main()