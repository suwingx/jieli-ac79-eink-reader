#!/usr/bin/env python3
"""Inject the reader into BANK 1 of the post-update firmware.

What changed versus the old bank2 build:
  * bank1 is now the live slot (tag 0x3F) and carries the resource pack right
    after cfg_tool, so the injected payload is inserted *before* it and the
    whole tail is shifted by the growth;
  * bank1's crt0 clears 0x41AA7C0..0x438C7C0, so the reader moves to 0x4390000;
  * the page frames no longer fit inside the app image (the slot ends at
    0x7F5000 where bank2 starts), so they are written into bank2's payload
    area and streamed into SDRAM by the reader on demand.
"""
import os
import struct
import subprocess
import sys

import crcmod

crc16 = crcmod.mkCrcFun(0x11021, initCrc=0, rev=False)
import lz4.block

# ---------------------------------------------------------------------------
# Paths. Every one can be overridden from the environment, so a clone can be
# built without editing this file. Set AC79_ROOT and the rest derives from it:
#
#   AC79_ROOT        working tree root            (default: author's layout)
#   AC79_BACKUP      backup directory
#   AC79_TMP_DIR     scratch directory
#   AC79_INJECT      reader sources (inject/)
#   AC79_TOOLCHAIN   dir holding clang.exe / pi32v2-ld.exe
#   AC79_M2/M3/M4    reader source stages
#   AC79_FRAMES      pre-rendered frame file (legacy frame reader only)
#   AC79_SRC_IMAGE   full flash dump to patch    (default: $TMP/dump_after_update.bin)
#   AC79_SRC_APP     bank1 app image to patch    (default: $TMP/bank1_new_app.bin)
#   AC79_TEST_FONT   font16.bin
#   AC79_TEST_TEXT   sample novel text
# ---------------------------------------------------------------------------
def _p(env, default):
    v = os.environ.get(env)
    return v if v else default


ROOT = _p('AC79_ROOT', r'D:\NewProject\jieli-ac79')
BK = _p('AC79_BACKUP', os.path.join(ROOT, 'backup'))
TMP = _p('AC79_TMP_DIR', os.path.join(ROOT, 'tmp'))
INJ = _p('AC79_INJECT', os.path.join(ROOT, 'inject'))
TC = _p('AC79_TOOLCHAIN', os.path.join(ROOT, 'jl-tc', 'pi32', 'bin'))
M2 = _p('AC79_M2', os.path.join(ROOT, 'm2'))
M3 = _p('AC79_M3', os.path.join(ROOT, 'm3'))
M4 = _p('AC79_M4', os.path.join(ROOT, 'm4'))

SRC_IMAGE = _p('AC79_SRC_IMAGE', os.path.join(TMP, 'dump_after_update.bin'))
SRC_APP = _p('AC79_SRC_APP', os.path.join(TMP, 'bank1_new_app.bin'))
FRAMES = _p('AC79_FRAMES', os.path.join(ROOT, 'frames.bin'))
TEST_FONT = _p('AC79_TEST_FONT', os.path.join(TMP, 'm1', 'font16.bin'))
TEST_TEXT = _p('AC79_TEST_TEXT', os.path.join(M2, 'novel.txt'))
FONT_FLASH = 0x006F8000
TEXT_FLASH = 0x00740000

IMG_BASE = 0x04000120
CODE_ADDR = 0x04390000          # high SDRAM, clear of the stock boot-sensitive region near 0x4390000
CALL_ADDR = 0x040001AA
FRAME_FLASH = 0x007F6000        # inside bank2's payload, 4 KB aligned
CHIPKEY = 0xF181

BANK_DIR = 0x6000
TABLE = BANK_DIR + 0x20
PAYLOAD_REL = 0x120

log_lines = []


def p(s=''):
    log_lines.append(s)
    try:
        print(s)
    except UnicodeEncodeError:
        print(s.encode('gbk', 'replace').decode('gbk', 'replace'))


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


def read_entry(img, index):
    off = TABLE + index * 32
    return bytearray(sfc(img[off:off + 32], off - TABLE))


def write_entry(img, index, entry):
    off = TABLE + index * 32
    entry[0:2] = crc16(bytes(entry[2:32])).to_bytes(2, 'little')
    img[off:off + 32] = sfc(bytes(entry), off - TABLE)


def compile_reader(page_count, orig_init_addr):
    with open(os.path.join(INJ, 'src', 'pages.h'), 'w', encoding='ascii') as f:
        f.write('#ifndef PAGES_H\n#define PAGES_H\n')
        f.write('#define FRAME_FLASH 0x%08Xu\n' % FRAME_FLASH)
        f.write('#define SFC_WINDOW 0x%08Xu\n' % 0x02000000)
        f.write('#define PAGE_COUNT %d\n' % page_count)
        f.write('#define ORIG_INIT_ADDR 0x%08Xu\n' % orig_init_addr)
        f.write('#define HOLD_TENTHS %d\n' % 1200)
        f.write('#define BOOT_GATE_TENTHS %d\n' % 30)
        f.write('#define JUMP_PAGES %d\n' % 40)
        f.write('#define PROGRESS_ADDR 0x%08Xu\n' % 0x00CCD000)
        f.write('#define PROGRESS_SLOTS %d\n' % 4)
        f.write('#define SAVE_STEP %d\n' % 4)
        # handoff ABI constants (no suffix: they are pasted into inline asm)
        f.write('#define CRT0_SP 0x%08X\n' % 0x01C14468)
        f.write('#define CRT0_RET_ADDR 0x%08X\n' % (CALL_ADDR + 6))
        f.write('#define STOCK_INIT_ADDR 0x%08X\n' % orig_init_addr)
        f.write('#endif\n')

    build_dir = os.path.join(INJ, 'build1')
    os.makedirs(build_dir, exist_ok=True)
    cflags = ['-target', 'pi32v2', '-integrated-as', '-mcpu=r3', '-Oz',
              '-ffreestanding', '-fno-common', '-ffunction-sections',
              '-fdata-sections', '-I' + os.path.join(INJ, 'src'),
              '-isystem', os.path.join(TC, '..', 'pi32v2-include'),
              '-DINJECT_NO_WDT=1'] + \
              (['-DFRAME_VIA_SPI=1'] if os.environ.get('SPIFRAME') else []) + \
              (['-DTE_STATIC_STATE=1'] if os.environ.get('TESTIMG') else []) + \
              (['-I', M3, '-I', M2, '-I', M4] if os.environ.get('TESTIMG') else []) + ['-w']
    objs = []
    if os.environ.get('TESTIMG'):
        entry = os.environ.get('TESTENTRY', 'test_entry.c')
        entry_path = os.path.join(M4, entry)
        if not os.path.exists(entry_path):
            entry_path = os.path.join(M3, entry)
        sources = [entry_path, 'epd_ssd1680.c', 'hal_ram.c',
                   'mini_libc.c', 'flash_wr.c',
                   os.path.join(M2, 'text_engine.c'),
                   os.path.join(M3, 'book_loader.c'),
                   os.path.join(M3, 'text_view.c'),
                   os.path.join(M4, 'lz4dec.c'),
                   os.path.join(M4, 'toc.c'),
                   os.path.join(M4, 'nav.c'),
                   os.path.join(M4, 'nav_draw.c')]
    elif os.environ.get('STUB'):
        sources = ['stub_main.c']
    else:
        sources = ['reader_main.c', 'epd_ssd1680.c', 'hal_ram.c', 'mini_libc.c', 'flash_wr.c']
    for s in sources:
        src = s if os.path.isabs(s) else os.path.join(INJ, 'src', s)
        obj = os.path.join(build_dir, os.path.basename(s).replace('.c', '.o'))
        r = subprocess.run([os.path.join(TC, 'clang.exe')] + cflags + ['-c', src, '-o', obj],
                           capture_output=True, text=True, errors='replace')
        if r.returncode != 0:
            p('COMPILE FAILED %s: %s' % (s, (r.stderr or '')[:400]))
            return None
        objs.append(obj)

    elf = os.path.join(build_dir, 'reader.elf')
    r = subprocess.run([os.path.join(TC, 'pi32v2-ld.exe'), '-T',
                        os.path.join(INJ, 'reader.ld'), '--gc-sections', '-o', elf] + objs,
                       capture_output=True, text=True, errors='replace')
    if r.returncode != 0:
        p('LINK FAILED: %s' % ((r.stderr or '')[:400]))
        return None

    # Hard gate: crt0 calls CODE_ADDR, so reader_entry MUST be linked exactly
    # there. It only lands there if it carries the .text.entry section attribute
    # (reader.ld KEEP(*(.text.entry)) comes first). A missing attribute silently
    # puts a helper at CODE_ADDR and the stock app boots instead - the exact bug
    # that cost two flash cycles. Fail the build rather than ship that.
    nm = subprocess.run([os.path.join(TC, 'llvm-nm.exe'), elf],
                        capture_output=True, text=True, errors='replace').stdout
    entry_addr = None
    for line in nm.splitlines():
        f2 = line.split()
        if len(f2) >= 3 and f2[2] == 'reader_entry':
            entry_addr = int(f2[0], 16)
    if entry_addr != CODE_ADDR:
        p('FATAL: reader_entry at %#x, expected %#x - add '
          '__attribute__((section(".text.entry"))) to reader_entry'
          % (entry_addr if entry_addr is not None else -1, CODE_ADDR))
        return None
    p('entry gate: reader_entry @ %#x OK' % entry_addr)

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
        p('cannot parse sections')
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
    p('reader code: %d bytes @ %#x' % (len(code), CODE_ADDR))
    if base != CODE_ADDR:
        p('  WARNING linked base %#x != %#x' % (base, CODE_ADDR))
    return bytes(code)


def main():
    page_count = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    out_name = sys.argv[2] if len(sys.argv) > 2 else 'inject_bank1.bin'

    p('=' * 66)
    p('INJECT INTO BANK 1 (%d pages, post-update firmware)' % page_count)
    p('=' * 66)

    img = bytearray(open(SRC_IMAGE, 'rb').read())
    app = open(SRC_APP, 'rb').read()
    frames = b'' if os.environ.get('STUB') else open(FRAMES, 'rb').read(page_count * 5808)
    p('app: %d bytes, frames: %d bytes' % (len(app), len(frames)))

    dh = bytearray(xor_stream(img[BANK_DIR:BANK_DIR + 0x20], 0xFFFF))
    bank_len = int.from_bytes(dh[8:12], 'little')
    p('bank1 dir head: tag=%#06x len=%#x' %
      (int.from_bytes(dh[6:8], 'little'), bank_len))

    entries = []
    for i in range(8):
        e = read_entry(img, i)
        name = e[16:32].split(b'\x00')[0]
        if crc16(bytes(e[2:32])) != int.from_bytes(e[0:2], 'little'):
            break
        entries.append(name)
        p('  %d %-14s addr=%#x len=%#x' % (i, name.decode('latin1'),
                                           int.from_bytes(e[4:8], 'little'),
                                           int.from_bytes(e[8:12], 'little')))
    assert entries[1].startswith(b'app.lz4'), 'unexpected table layout'

    old_stream_len = int.from_bytes(read_entry(img, 1)[8:12], 'little')

    # displaced stock init, taken from the image itself
    co = CALL_ADDR - IMG_BASE
    orig = app[co:co + 6]
    if orig[0:2] != b'\x80\xff':
        p('crt0 site is not a long call: %s' % orig.hex())
        return
    ORIG_INIT = (CALL_ADDR + 6 + int.from_bytes(orig[2:6], 'little')) & 0xFFFFFFFF
    p('displaced stock init at %#x' % ORIG_INIT)

    code = compile_reader(page_count, ORIG_INIT)
    if code is None:
        return

    new_app = bytearray(app)
    new_app[co:co + 6] = encode_call(CALL_ADDR, CODE_ADDR)
    code_off = CODE_ADDR - IMG_BASE
    if len(new_app) > code_off:
        p('ERROR app overlaps code slot')
        return
    new_app += bytes(code_off - len(new_app))
    new_app += code
    p('decompressed image: %d bytes (%.2f MB)' % (len(new_app), len(new_app) / 1048576))

    stream = struct.pack('<IIII', 0, 0, 0x4000, len(new_app)) + \
             lz4.block.compress(bytes(new_app), store_size=False, mode='high_compression')
    delta = len(stream) - old_stream_len
    p('stream %d bytes (was %d), delta %+d' % (len(stream), old_stream_len, delta))

    # shift cfg_tool + the resource pack down by delta.
    # The image is stored scrambled with a *position dependent* keystream, so the
    # tail has to be unscrambled at the old address and rescrambled at the new one.
    tail_start = TABLE + int.from_bytes(read_entry(img, 2)[4:8], 'little')
    tail_end = BANK_DIR + bank_len
    tail_plain = sfc(bytes(img[tail_start:tail_end]), tail_start - TABLE)
    p('tail (cfg_tool + resources): %#x..%#x = %d bytes' %
      (tail_start, tail_end, len(tail_plain)))
    new_tail_start = tail_start + delta
    p('new slot end: %#x (frames start %#x)' % (tail_end + delta, FRAME_FLASH))
    if tail_end + delta >= FRAME_FLASH:
        p('ERROR slot would run into the frame area')
        return

    img[new_tail_start:new_tail_start + len(tail_plain)] = sfc(tail_plain, new_tail_start - TABLE)
    if delta < 0:
        img[new_tail_start + len(tail_plain):tail_end] = b'\xff' * (-delta)

    # payload
    pay = TABLE + PAYLOAD_REL
    img[pay:pay + len(stream)] = sfc(stream, PAYLOAD_REL)

    # cfg_tool entry moves
    cfg = read_entry(img, 2)
    cfg[4:8] = (int.from_bytes(cfg[4:8], 'little') + delta).to_bytes(4, 'little')
    write_entry(img, 2, cfg)

    # app_area_head.len is the *resource base offset* (cfg_tool end), not the
    # stream length: in the OTA image it equals cfg_addr + cfg_len exactly, and
    # TABLE + len lands on the first byte of the resource pack.
    cfg_end = int.from_bytes(cfg[4:8], 'little') + int.from_bytes(cfg[8:12], 'little')

    lz = read_entry(img, 1)
    lz[8:12] = len(stream).to_bytes(4, 'little')
    lz[2:4] = crc16(stream).to_bytes(2, 'little')
    write_entry(img, 1, lz)

    # dcrc covers rel 0x20 .. cfg_end, so the plaintext window must reach it
    plain = sfc(bytes(img[TABLE:TABLE + cfg_end + 0x20]), 0)
    ah = read_entry(img, 0)
    ah[2:4] = crc16(plain[0x20:cfg_end]).to_bytes(2, 'little')
    ah[8:12] = cfg_end.to_bytes(4, 'little')
    write_entry(img, 0, ah)

    dh[8:12] = (bank_len + delta).to_bytes(4, 'little')
    dh[0:2] = crc16(bytes(dh[2:32])).to_bytes(2, 'little')
    img[BANK_DIR:BANK_DIR + 0x20] = xor_stream(bytes(dh), 0xFFFF)

    # frames into bank2's payload area, raw
    if frames:
        img[FRAME_FLASH:FRAME_FLASH + len(frames)] = frames

    # test image: font and book go into the free gap between bank1's slot and
    # bank2's directory head. They are read back by the reader with flash_read
    # (raw SPI 0x03), which does NOT descramble - so they must be stored RAW,
    # exactly like the page frames. Storing them sfc()-scrambled made the device
    # read garbage and fail the CRC in ~2 s (the all-black failure screen).
    if os.environ.get('TESTIMG'):
        font = open(TEST_FONT, 'rb').read()
        text = open(TEST_TEXT, 'rb').read()
        slot_end = BANK_DIR + int.from_bytes(dh[8:12], 'little')
        if slot_end > FONT_FLASH:
            p('BANK1 slot ends at %#x, past FONT_FLASH %#x - move the blobs'
              % (slot_end, FONT_FLASH))
            return 1
        img[FONT_FLASH:FONT_FLASH + len(font)] = font
        img[TEXT_FLASH:TEXT_FLASH + len(text)] = text
        if TEXT_FLASH + len(text) >= 0x7F5000:
            p('text would run into bank2 directory head')
            return 1
        p('test blobs (RAW): font %d B at %#x, text %d B at %#x (gap ends %#x)'
          % (len(font), FONT_FLASH, len(text), TEXT_FLASH, TEXT_FLASH + len(text)))

    # ---- compressed book volumes (VOLUMES=1) -------------------------------
    # The novel lives LZ4-compressed in three slots outside every region the
    # firmware uses: two halves of bank2's payload (the old app there is never
    # booted) and the free area past the progress/bookmark sectors.
    if os.environ.get('VOLUMES'):
        vol_slots = [(0x007F6000, 'vol0.lz4'),
                     (0x00A3C000, 'vol1.lz4'),
                     (0x00CD2000, 'vol2.lz4')]
        prev_end = 0x7F5000 + 0x140          # bank2 directory head ends here
        for addr, name in vol_slots:
            path = os.path.join(M4, 'book', name)
            blob = open(path, 'rb').read()
            if addr < prev_end:
                p('volume %s at %#x overlaps, previous ends %#x'
                  % (name, addr, prev_end))
                return 1
            img[addr:addr + len(blob)] = blob
            prev_end = addr + len(blob)
            p('volume %s: %d B at %#x..%#x' % (name, len(blob), addr, addr + len(blob)))
        if prev_end > 0xFE4000:
            p('volumes run into the VM area (end %#x)' % prev_end)
            return 1

    out = os.path.join(BK, out_name)
    open(out, 'wb').write(img)
    p('wrote %s' % out)

    # ---- verify ----
    p()
    p('--- verify ---')
    v = open(out, 'rb').read()
    vdh = xor_stream(v[BANK_DIR:BANK_DIR + 0x20], 0xFFFF)
    p('dir head crc: %s  len=%#x' %
      (crc16(vdh[2:32]) == int.from_bytes(vdh[0:2], 'little'),
       int.from_bytes(vdh[8:12], 'little')))
    for i in (0, 1, 2):
        e = sfc(v[TABLE + i * 32:TABLE + i * 32 + 32], i * 32)
        p('  entry %d crc=%s dcrc=%#06x size=%#x addr=%#x' %
          (i, crc16(e[2:32]) == int.from_bytes(e[0:2], 'little'),
           int.from_bytes(e[2:4], 'little'), int.from_bytes(e[8:12], 'little'),
           int.from_bytes(e[4:8], 'little')))
    lzsz = int.from_bytes(sfc(v[TABLE + 32:TABLE + 64], 0x20)[8:12], 'little')
    back = sfc(v[pay:pay + lzsz], PAYLOAD_REL)
    hdr = [int.from_bytes(back[k:k + 4], 'little') for k in range(0, 16, 4)]
    dec = lz4.block.decompress(back[16:], uncompressed_size=hdr[3])
    p('  decompressed %d bytes, matches: %s' % (len(dec), bytes(dec) == bytes(new_app)))
    p('  call site: %s' % dec[co:co + 6].hex())
    cfg2 = sfc(v[TABLE + 64:TABLE + 96], 0x40)
    cfg2_addr = int.from_bytes(cfg2[4:8], 'little')
    cfg2_len = int.from_bytes(cfg2[8:12], 'little')
    ah_val = int.from_bytes(sfc(v[TABLE:TABLE + 32], 0)[8:12], 'little')
    pack_base = TABLE + cfg2_addr + cfg2_len
    p('  cfg_tool at rel %#x -> flash %#x (ends %#x)' %
      (cfg2_addr, TABLE + cfg2_addr, pack_base))
    p('  app_area_head.len=%#x  TABLE+len=%#x  pack base=%#x  %s'
      % (ah_val, TABLE + ah_val, pack_base,
         'match' if TABLE + ah_val == pack_base else 'MISMATCH'))
    p('  frames at %#x..%#x' % (FRAME_FLASH, FRAME_FLASH + len(frames)))

    open(os.path.join(TMP, 'inject_bank1_log.txt'), 'w', encoding='utf-8').write(
        '\n'.join(log_lines))


if __name__ == '__main__':
    main()
