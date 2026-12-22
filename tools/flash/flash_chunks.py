"""Flash the image in 1 MB erase+write chunks. Each run uses a PID-private temp
directory and creates every chunk file immediately before writing it, so concurrent
runs (or a stray cleanup of shared w_*.bin) can never pull a file out from under us.

Environment:
    JL_RUN      path to run_jl.py       (default: this directory)
    JL_DEVICE   device for run_jl.py    (default: jl:WL82, resolved dynamically)
    AC79_TMP    scratch directory       (default: system temp)
usage:
    python flash_chunks.py <image.bin>
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.environ.get('JL_RUN') or os.path.join(HERE, 'run_jl.py')
if len(sys.argv) < 2:
    raise SystemExit('usage: python flash_chunks.py <image.bin>')
IMG = sys.argv[1]
TMP = os.path.join(os.environ.get('AC79_TMP') or tempfile.gettempdir(),
                   'ac79_fl_%d' % os.getpid())
os.makedirs(TMP, exist_ok=True)
CH = 0x100000
DEV = os.environ.get('JL_DEVICE', 'jl:WL82')


def tool(cmds):
    r = subprocess.run([sys.executable, RUN, '--device', DEV] + cmds,
                       capture_output=True, text=True, errors='replace')
    ok = r.returncode == 0 and 'Traceback' not in (r.stdout or '') + (r.stderr or '')
    return ok, ((r.stdout or '') + (r.stderr or ''))


img = open(IMG, 'rb').read()
n = (len(img) + CH - 1) // CH
print('image %d bytes in %d chunks (tmp %s)' % (len(img), n, TMP))

for i in range(n):
    addr = i * CH
    data = img[i * CH:(i + 1) * CH]
    part = os.path.join(TMP, 'c_%02d.bin' % i)
    for attempt in range(3):
        open(part, 'wb').write(data)          # recreate right before every attempt
        ok, out = tool(['erase %d %d' % (addr, CH),
                        'write %d %s' % (addr, part.replace('\\', '/'))])
        if ok:
            print('chunk %02d written (%d bytes)' % (i, len(data)))
            break
        print('chunk %02d attempt %d failed' % (i, attempt + 1))
    else:
        print('chunk %02d FAILED' % i)
    sys.stdout.flush()
