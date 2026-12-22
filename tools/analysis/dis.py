#!/usr/bin/env python3
"""Wrap a flat firmware blob as an ELF and disassemble a range.

usage: dis.py <binary> <load_addr> <start> <stop>
"""
import os
import subprocess
import sys

TC = r'D:\NewProject\jieli-ac79\jl-tc\pi32\bin'
EXT = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main\backup\extracted'


def wrap(bin_path, load_addr, tag):
    asm = os.path.join(EXT, 'w_%s.s' % tag)
    lds = os.path.join(EXT, 'w_%s.ld' % tag)
    obj = os.path.join(EXT, 'w_%s.o' % tag)
    elf = os.path.join(EXT, 'w_%s.elf' % tag)
    with open(asm, 'w', encoding='ascii') as f:
        f.write('    .section .text.app, "ax", @progbits\n')
        f.write('    .global blob_start\n')
        f.write('blob_start:\n')
        f.write('    .incbin "%s"\n' % bin_path.replace('\\', '/'))
    with open(lds, 'w', encoding='ascii') as f:
        f.write('ENTRY(blob_start)\n')
        f.write('SECTIONS {\n')
        f.write('    . = %#x;\n' % load_addr)
        f.write('    .text : { *(.text.app) }\n')
        f.write('    /DISCARD/ : { *(.comment) *(.note*) }\n')
        f.write('}\n')
    r = subprocess.run([os.path.join(TC, 'clang.exe'), '-target', 'pi32v2',
                        '-integrated-as', '-mcpu=r3', '-c', asm, '-o', obj],
                       capture_output=True, text=True, errors='replace')
    if r.returncode:
        print('clang failed: ' + (r.stderr or '')[:300])
        return None
    r = subprocess.run([os.path.join(TC, 'pi32v2-ld.exe'), '-T', lds, '-o', elf, obj],
                       capture_output=True, text=True, errors='replace')
    if r.returncode:
        print('ld failed: ' + (r.stderr or '')[:300])
        return None
    return elf


def disasm(bin_path, load_addr, start, stop, tag='x'):
    elf = wrap(bin_path, load_addr, tag)
    if not elf:
        return
    r = subprocess.run([os.path.join(TC, 'llvm-objdump.exe'), '-d',
                        '--start-address', hex(start), '--stop-address', hex(stop), elf],
                       capture_output=True, text=True, errors='replace')
    for line in ((r.stdout or '') + (r.stderr or '')).splitlines():
        if line.strip() and 'file format' not in line:
            print(line)


if __name__ == '__main__':
    binp = sys.argv[1]
    load = int(sys.argv[2], 0)
    start = int(sys.argv[3], 0)
    stop = int(sys.argv[4], 0)
    disasm(binp, load, start, stop, os.path.basename(binp).split('.')[0])