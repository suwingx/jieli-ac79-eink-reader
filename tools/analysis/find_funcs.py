"""Given a __func__ string address, find code that references it, then walk back to
the enclosing function prologue. That yields the real function entry address."""
import re
import struct

BASE = 0x4000120
APP = open(r'D:\NewProject\jieli-ac79\tmp\app_b1.bin', 'rb').read()
DIS = open(r'D:\NewProject\jieli-ac79\tmp\app_b1_dis.txt', encoding='utf-8', errors='replace').read().splitlines()

# index disassembly by address
lines = []
for ln in DIS:
    m = re.match(r'\s*([0-9a-f]+):', ln)
    if m:
        lines.append((int(m.group(1), 16), ln.rstrip()))


def refs(va, limit=6):
    pat = struct.pack('<I', va)
    out, i = [], 0
    while len(out) < limit:
        j = APP.find(pat, i)
        if j < 0:
            break
        out.append(BASE + j)
        i = j + 1
    return out


def func_start(addr, back=400):
    """walk back to the nearest 'push {rets, ...}' prologue"""
    idx = None
    for k, (a, ln) in enumerate(lines):
        if a >= addr:
            idx = k
            break
    if idx is None:
        return None
    for k in range(idx, max(0, idx - back), -1):
        ln = lines[k][1]
        if '[--sp] = {rets' in ln or '[--sp] = rets' in ln:
            return lines[k][0]
    return None


for name, va in (('f_read', 0x412b50d), ('fs_open', 0x412b6d1), ('f_write', 0x412b7d4),
                 ('lv_fs_open', 0x412c0f9), ('fs_dir_open', 0x412c3bc)):
    print('=== %s  string @ %#x ===' % (name, va))
    for r in refs(va):
        fs = func_start(r)
        print('   ref %#x -> enclosing func ~%s' % (r, ('%#x' % fs) if fs else '?'))
    print()