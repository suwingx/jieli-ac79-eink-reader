"""Dump the 16 MB flash in 1 MB chunks, one tool invocation per chunk so a USB
drop only costs that chunk; then concatenate and hash."""
import os
import subprocess
import sys

ROOT = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main'
RUN = os.path.join(ROOT, 'jlwin', 'run_jl.py')
OUT = r'D:\NewProject\jieli-ac79\tmp\dump_after_update.bin'
CH = 0x100000
N = 16

parts = []
for i in range(N):
    part = r'D:\NewProject\jieli-ac79\tmp\part_%02d.bin' % i
    parts.append(part)
    if os.path.exists(part) and os.path.getsize(part) == CH:
        print('chunk %d cached' % i)
        continue
    cmd = 'read %d %d %s' % (i * CH, CH, part.replace('\\', '/'))
    r = subprocess.run([sys.executable, RUN, '--device', r'\\.\PhysicalDrive1', cmd],
                       capture_output=True, text=True, errors='replace')
    ok = os.path.exists(part) and os.path.getsize(part) == CH
    tail = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-1:] or ['']
    print('chunk %d %s  %s' % (i, 'ok' if ok else 'FAIL', tail[0][:120]))

have = [p for p in parts if os.path.exists(p) and os.path.getsize(p) == CH]
print('chunks complete: %d/%d' % (len(have), N))

if len(have) == N:
    with open(OUT, 'wb') as f:
        for p in parts:
            f.write(open(p, 'rb').read())
    print('wrote', OUT, os.path.getsize(OUT))
else:
    print('incomplete, image not assembled')