"""Iteratively resolve the SDK link plumbing.

The SDK expects its own linker script (section begin/end symbols) and one log-tag
constant per module. Rather than guessing, this script links, reads the undefined
symbols, classifies them, appends the mechanical ones (section symbols, log tags)
and retries until only real code symbols are left."""
import io
import os
import re
import subprocess
import sys

TC = r'D:\NewProject\jieli-ac79\jl-tc\pi32\bin'
WORK = r'D:\NewProject\jieli-ac79\m4\libwork'
BUILD = r'D:\NewProject\jieli-ac79\m4\build_sd'
LDS = r'D:\NewProject\jieli-ac79\m4\sd.ld'
COMPAT = r'D:\NewProject\jieli-ac79\m4\sdk_compat.c'
COMPAT_OBJ = r'D:\NewProject\jieli-ac79\m4\sdk_compat.o'

OBJS = [
    r'D:\NewProject\jieli-ac79\m4\sd_probe.o',
    r'D:\NewProject\jieli-ac79\m3\build\te_fw_stub.o',
    r'D:\NewProject\jieli-ac79\m4\mini_libc.o',
    r'D:\NewProject\jieli-ac79\m4\sdk_compat.o',
]
LIBS = [os.path.join(WORK, n + '_native.a')
        for n in ('fs', 'cpu', 'system', 'common_lib')]

SECTION_SYMS = []          # (name) pairs discovered
LOG_TAGS = set()
CONFIGS = set()
UNKNOWN = set()


def link():
    cmd = ([os.path.join(TC, 'pi32v2-ld.exe'), '-T', LDS, '--gc-sections',
            '-u', 'sd_probe', '-u', 'reader_entry',
            '-o', os.path.join(BUILD, 'sd.elf')] + OBJS + LIBS)
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def undefined_symbols(text):
    return set(re.findall(r"undefined reference to `([^']+)'", text))


def add_section_symbols(names):
    """wrap every unknown *_begin/_end pair in an empty section in the linker script"""
    for n in names:
        if n in SECTION_SYMS:
            continue
        SECTION_SYMS.append(n)
    # rebuild script
    src = io.open(r'D:\NewProject\jieli-ac79\inject\reader.ld', encoding='utf-8').read()
    marker = '    /DISCARD/ : { *(.comment) *(.note*) }'
    block = ''
    # group pairs
    groups = {}
    for n in SECTION_SYMS:
        m = re.match(r'(.+)_begin$', n)
        if m:
            groups.setdefault(m.group(1), {})['begin'] = n
        m = re.match(r'(.+)_end$', n)
        if m:
            groups.setdefault(m.group(1), {})['end'] = n
    for g, v in groups.items():
        if 'begin' in v and 'end' in v:
            block += ('    .%s ALIGN(4) : {\n'
                      '        %s = .;\n'
                      '        KEEP(*(.%s))\n'
                      '        KEEP(*(.%s.*))\n'
                      '        %s = .;\n'
                      '    }\n') % (g, v['begin'], g, g, v['end'])
    base = src.split('    /DISCARD/')[0]
    io.open(LDS, 'w', encoding='utf-8').write(base + block + marker + '\n}\n')


def add_defs(logs, consts):
    s = io.open(COMPAT, encoding='utf-8').read()
    add = ''
    for t in sorted(logs):
        if t not in LOG_TAGS:
            LOG_TAGS.add(t)
            add += 'const char %s = 0;\n' % t
    for c in sorted(consts):
        if c not in CONFIGS:
            CONFIGS.add(c)
            add += 'const int %s = 0;\n' % c
    if add:
        io.open(COMPAT, 'a', encoding='utf-8').write('\n/* auto */\n' + add)
        r = subprocess.run([os.path.join(TC, 'clang.exe'), '-target', 'pi32v2',
                            '-integrated-as', '-mcpu=r3', '-Oz', '-ffreestanding',
                            '-fno-common', '-w', '-c', COMPAT, '-o', COMPAT_OBJ],
                           capture_output=True, text=True, errors='replace')
        if r.returncode != 0:
            print('compat compile failed:', (r.stderr or '')[:300])
            sys.exit(1)


def main():
    os.makedirs(BUILD, exist_ok=True)
    # start from a clean linker script copy
    io.open(LDS, 'w', encoding='utf-8').write(
        io.open(r'D:\NewProject\jieli-ac79\inject\reader.ld', encoding='utf-8').read())

    for it in range(12):
        rc, out = link()
        if rc == 0:
            print('LINK OK after %d rounds' % it)
            return 0
        und = undefined_symbols(out)
        if not und:
            print('link failed without undefined symbols:\n', out[:600])
            return 1
        secs = {s for s in und if s.endswith('_begin') or s.endswith('_end')}
        logs = {s for s in und if s.startswith('log_tag_const_')}
        consts = {s for s in und if re.match(r'^[A-Z][A-Z0-9_]+$', s)}
        rest = und - secs - logs - consts
        print('round %d: %d undefined (%d sections, %d logs, %d consts, %d other)'
              % (it, len(und), len(secs), len(logs), len(consts), len(rest)))
        if rest:
            print('   other:', ' '.join(sorted(rest))[:300])
        if not secs and not logs and not consts:
            print('no mechanical fixes left')
            return 1
        if secs:
            add_section_symbols(secs)
        add_defs(logs, consts)
    return 1


if __name__ == '__main__':
    sys.exit(main())