"""Bring the flash in line with the image: every 256 KB block is read back, and
only the blocks that differ get erased, rewritten and verified again."""
import os
import subprocess
import sys

ROOT = r'D:\NewProject\jieli-ac79\momo-gomoku-src\momo-gomoku-main'
RUN = os.path.join(ROOT, 'jlwin', 'run_jl.py')
IMG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'backup', 'inject_combo.bin')
TMP = os.path.join(r'D:\NewProject\jieli-ac79\tmp', 'fr_%d' % os.getpid())
os.makedirs(TMP, exist_ok=True)
DEV = r'\\.\PhysicalDrive1'
BLK = 0x40000


def tool(cmds):
    r = subprocess.run([sys.executable, RUN, '--device', DEV] + cmds,
                       capture_output=True, text=True, errors='replace')
    out = (r.stdout or '') + (r.stderr or '')
    return (r.returncode == 0 and 'Traceback' not in out), out


img = open(IMG, 'rb').read()
n = (len(img) + BLK - 1) // BLK
bad = []

for i in range(n):
    addr = i * BLK
    want = img[addr:addr + BLK]
    read_f = os.path.join(TMP, 'r_%03d.bin' % i)
    for a in range(3):
        if os.path.exists(read_f):
            os.remove(read_f)
        ok, _ = tool(['read %d %d %s' % (addr, BLK, read_f.replace('\\', '/'))])
        if ok and os.path.exists(read_f) and open(read_f, 'rb').read() == want:
            break
    else:
        bad.append(i)
print('blocks needing rewrite:', bad)
sys.stdout.flush()

for i in bad:
    addr = i * BLK
    want = img[addr:addr + BLK]
    part = os.path.join(TMP, 'w_%03d.bin' % i)
    open(part, 'wb').write(want)
    ver = os.path.join(TMP, 'v_%03d.bin' % i)
    for attempt in range(5):
        ok, _ = tool(['erase %d %d' % (addr, BLK), 'write %d %s' % (addr, part.replace('\\', '/'))])
        if not ok:
            print('block %d write attempt %d failed' % (i, attempt + 1))
            continue
        if os.path.exists(ver):
            os.remove(ver)
        tool(['read %d %d %s' % (addr, BLK, ver.replace('\\', '/'))])
        if os.path.exists(ver) and open(ver, 'rb').read() == want:
            print('block %d repaired' % i)
            break
        print('block %d verify failed (attempt %d)' % (i, attempt + 1))
    else:
        print('block %d FAILED' % i)
sys.stdout.flush()