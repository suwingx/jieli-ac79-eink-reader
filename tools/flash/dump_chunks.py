"""Dump the whole 16 MB flash in 1 MB chunks, one tool invocation per chunk so a
USB drop only costs that chunk; then concatenate and hash.

Always run this before changing anything: without a full backup there is no way
back from a bad image.

Environment:
    JL_RUN      path to run_jl.py       (default: this directory)
    JL_DEVICE   device for run_jl.py    (default: jl:WL82, resolved dynamically)
    AC79_TMP    scratch directory       (default: system temp)
usage:
    python dump_chunks.py [out.bin]     (default: ./flash_dump.bin)

Existing part files of the right size are reused, so an interrupted dump resumes.
"""
import hashlib
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.environ.get('JL_RUN') or os.path.join(HERE, 'run_jl.py')
TMP = os.path.join(os.environ.get('AC79_TMP') or tempfile.gettempdir(), 'ac79_dump')
os.makedirs(TMP, exist_ok=True)
DEV = os.environ.get('JL_DEVICE', 'jl:WL82')

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.getcwd(), 'flash_dump.bin')
CH = 0x100000
N = 16                      # 16 MB total

if not os.path.isfile(RUN):
    raise SystemExit('run_jl.py not found at %s (set JL_RUN)' % RUN)

parts = []
for i in range(N):
    part = os.path.join(TMP, 'part_%02d.bin' % i)
    parts.append(part)
    if os.path.exists(part) and os.path.getsize(part) == CH:
        print('chunk %d cached' % i)
        continue
    cmd = 'read %d %d %s' % (i * CH, CH, part.replace('\\', '/'))
    r = subprocess.run([sys.executable, RUN, '--device', DEV, cmd],
                       capture_output=True, text=True, errors='replace')
    ok = os.path.exists(part) and os.path.getsize(part) == CH
    tail = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-1:] or ['']
    print('chunk %d %s  %s' % (i, 'ok' if ok else 'FAIL', tail[0][:120]))
    sys.stdout.flush()

have = [p for p in parts if os.path.exists(p) and os.path.getsize(p) == CH]
print('chunks complete: %d/%d' % (len(have), N))

if len(have) == N:
    h = hashlib.sha256()
    with open(OUT, 'wb') as f:
        for p in parts:
            data = open(p, 'rb').read()
            f.write(data)
            h.update(data)
    print('wrote %s (%d bytes)' % (OUT, os.path.getsize(OUT)))
    print('sha256: %s' % h.hexdigest().upper())
    print('keep this hash and the file safe - it is your only way back')
else:
    raise SystemExit('incomplete, image not assembled')
