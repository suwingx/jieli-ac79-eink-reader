"""Flash the image in 1 MB erase+write chunks. Each run uses a PID-private temp
directory and creates every chunk file immediately before writing it, so concurrent
runs (or a stray cleanup of shared w_*.bin) can never pull a file out from under us."""
import os
import subprocess
import sys

ROOT = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main'
RUN = os.path.join(ROOT, 'jlwin', 'run_jl.py')
IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'backup', 'inject_bank1.bin')
TMP = os.path.join(r'D:\NewProject\jieli-ac79\tmp', 'fl_%d' % os.getpid())
os.makedirs(TMP, exist_ok=True)
CH = 0x100000
DEV = r'\\.\PhysicalDrive1'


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