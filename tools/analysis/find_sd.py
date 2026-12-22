"""Find SD/FAT related strings in the app blob, then locate code that references
their addresses (pi32v2 loads literals as imm32, so the VA appears little-endian)."""
import os
import re
import struct

BASE = 0x4000120
APP = open(r'D:\NewProject\jieli-ac79\tmp\app_b1.bin', 'rb').read()
DIS = open(r'D:\NewProject\jieli-ac79\tmp\app_b1_dis.txt', encoding='utf-8', errors='replace').read().splitlines()

TARGETS = [
    b'[SD]sd0 init !',
    b'[SD]sd0 open !',
    b'[SD]sd1 init !',
    b'storage/sd0/C/book/',
    b'storage/sd0/C/',
    b'storage/sd1/C/',
    b'unmount %s',
    b'sd0',
]


def find_all(hay, needle, limit=6):
    out, i = [], 0
    while len(out) < limit:
        j = hay.find(needle, i)
        if j < 0:
            break
        out.append(j)
        i = j + 1
    return out


def refs_to(va, limit=8):
    pat = struct.pack('<I', va)
    out, i = [], 0
    while len(out) < limit:
        j = APP.find(pat, i)
        if j < 0:
            break
        out.append(BASE + j)
        i = j + 1
    return out


def show(addr, before=6, after=10):
    """print disassembly lines around addr"""
    out = []
    for idx, line in enumerate(DIS):
        m = re.match(r'\s*([0-9a-f]+):', line)
        if not m:
            continue
        a = int(m.group(1), 16)
        if addr - before * 6 <= a <= addr + after * 6:
            out.append(line.rstrip())
    return out


for t in TARGETS:
    offs = find_all(APP, t)
    if not offs:
        continue
    print('=== %r ===' % t.decode('latin1'))
    for o in offs:
        va = BASE + o
        print('  string @ %#x' % va)
        for r in refs_to(va):
            print('    ref from %#x' % r)
            for l in show(r):
                print('      ' + l)
    print()