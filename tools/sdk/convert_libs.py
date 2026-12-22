"""Convert the SDK's LTO bitcode archives into native pi32v2 objects.

Jieli ships fs.a / cpu.a / system.a / common_lib.a as LLVM bitcode (LTO); GNU ld
cannot read them and the LLVMgold plugin refuses to load, but clang with `-x ir`
compiles each member to a real object. Members are extracted by index so duplicate
names survive (fs.a carries two different fat_compact objects)."""
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ar_extract import extract

TC = r'D:\NewProject\jieli-ac79\jl-tc\pi32\bin'
WORK = r'D:\NewProject\jieli-ac79\m4\libwork'
LIBS = [
    r'D:\NewProject\jieli-ac79\fw-AC79_AIoT_SDK\cpu\wl82\liba\fs.a',
    r'D:\NewProject\jieli-ac79\fw-AC79_AIoT_SDK\cpu\wl82\liba\cpu.a',
    r'D:\NewProject\jieli-ac79\fw-AC79_AIoT_SDK\cpu\wl82\liba\system.a',
    r'D:\NewProject\jieli-ac79\fw-AC79_AIoT_SDK\cpu\wl82\liba\common_lib.a',
]


def main():
    for arc in LIBS:
        base = os.path.splitext(os.path.basename(arc))[0]
        srcdir = os.path.join(WORK, base + '_mm')
        outdir = os.path.join(WORK, base + '_native')
        for d in (srcdir, outdir):
            if os.path.isdir(d):
                shutil.rmtree(d)
            os.makedirs(d)

        members = extract(arc, srcdir)
        ok = fail = 0
        objs = []
        fails = []
        for m in members:
            src = os.path.join(srcdir, m)
            body = open(src, 'rb').read()
            obj = os.path.join(outdir, m + '.o')
            if body[:4] == b'\x7fELF':
                shutil.copyfile(src, obj)         # already a native object
                ok += 1
                objs.append(obj)
                continue
            bc = src + '.bc'
            shutil.copyfile(src, bc)
            r = subprocess.run([os.path.join(TC, 'clang.exe'), '-target', 'pi32v2',
                                '-mcpu=r3', '-Oz', '-c', '-x', 'ir', bc, '-o', obj],
                               capture_output=True, text=True, errors='replace')
            if r.returncode == 0 and os.path.exists(obj):
                ok += 1
                objs.append(obj)
            else:
                fail += 1
                fails.append((m, (r.stderr or '')[:120].replace('\n', ' ')))
        nlib = os.path.join(WORK, base + '_native.a')
        if os.path.exists(nlib):
            os.unlink(nlib)
        subprocess.run([os.path.join(TC, 'llvm-ar.exe'), 'rcs', nlib] + objs,
                       capture_output=True)
        print('%-12s %3d members, %3d ok, %2d failed -> %s (%.2f MB)'
              % (base, len(members), ok, fail, os.path.basename(nlib),
                 os.path.getsize(nlib) / 1048576 if os.path.exists(nlib) else 0))
        for m, err in fails[:3]:
            print('    FAIL %s: %s' % (m, err))


if __name__ == '__main__':
    main()