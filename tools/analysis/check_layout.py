"""Build-time layout guard for the split layout:
  .text/.rodata/.data  -> low code slot, must stay below BL_CODE_LIMIT
  .bss                 -> relocated high (0x4700000), must not overlap the
                          page-table / font / text buffers
"""
import re
import subprocess
import sys

OBJDUMP = r'D:\NewProject\jieli-ac79\jl-tc\pi32\bin\llvm-objdump.exe'
NM = r'D:\NewProject\jieli-ac79\jl-tc\pi32\bin\llvm-nm.exe'
HEADER = r'D:\NewProject\jieli-ac79\m3\book_loader.h'


def hconst(name):
    src = open(HEADER, encoding='utf-8').read()
    m = re.search(r'#define\s+%s\s+(0x[0-9A-Fa-f]+)u' % name, src)
    return int(m.group(1), 16) if m else None


def sections(elf):
    out = subprocess.run([OBJDUMP, '-section-headers', elf], capture_output=True, text=True).stdout
    found = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 5 and p[1] in ('.text', '.rodata', '.data', '.bss'):
            try:
                found[p[1]] = (int(p[3], 16), int(p[2], 16))
            except ValueError:
                pass
    return found


def main():
    elf = sys.argv[1] if len(sys.argv) > 1 else r'D:\NewProject\jieli-ac79\inject\build1\reader.elf'
    s = sections(elf)
    limit = hconst('BL_CODE_LIMIT')
    pt = hconst('BL_PAGE_TABLE')
    font = hconst('BL_FONT_BASE')
    text = hconst('BL_TEXT_BASE')
    text_max = hconst('BL_TEXT_MAX')

    low_end = max(s[n][0] + s[n][1] for n in ('.text', '.rodata', '.data') if n in s)
    bss_start, bss_size = s.get('.bss', (0, 0))
    bss_end = bss_start + bss_size

    buf_lo = pt
    buf_hi = text + text_max

    print('code slot end   : %#x  (limit %#x)  %s' %
          (low_end, limit, 'OK' if low_end <= limit else 'OVER'))
    print('.bss            : %#x..%#x' % (bss_start, bss_end))
    print('buffer region   : %#x..%#x' % (buf_lo, buf_hi))

    bss_overlap = bss_start < buf_hi and buf_lo < bss_end
    ok = (low_end <= limit) and not bss_overlap and bss_end <= 0x4800000
    print('bss overlaps buffers:', bss_overlap)
    print('layout consistent   :', ok)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())