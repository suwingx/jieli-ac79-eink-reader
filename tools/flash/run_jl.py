#!/usr/bin/env python3
"""Windows runner for kagaimiq's jl-uboot-tool (the Win32 SCSI pass-through backend).

Windows equivalent of jlmac/run_jl.py. Adds a dynamic "jl:<CHIP>" device resolver
so the tool keeps finding the device across the UDISK -> UBOOT re-enumeration
(the HardDiskVolume number can change when the chip reboots into download mode).

usage: python jlwin/run_jl.py [--script NAME] [tool args...]
  --script NAME   tool script to run (default jluboottool.py; e.g. jlrunner.py)
  --device jl:WL82   resolves to the live JieLi volume each time it is opened

Run from an elevated terminal if SCSI pass-through is denied.
"""
import os
import runpy
import sys

here = os.path.dirname(os.path.abspath(__file__))

# Locate kagaimiq/jl-uboot-tool. Override with JL_UBOOT_TOOL when it lives
# elsewhere. The defaults cover this repo (tools/flash -> ../../third_party)
# and the author's original checkout (jlwin -> ../third_party).
tool = os.environ.get('JL_UBOOT_TOOL')
if not tool:
    for cand in (os.path.join(here, '..', 'third_party', 'jl-uboot-tool'),
                 os.path.join(here, '..', '..', 'third_party', 'jl-uboot-tool'),
                 os.path.join(here, '..', '..', '..', 'third_party', 'jl-uboot-tool')):
        if os.path.isdir(cand):
            tool = os.path.abspath(cand)
            break
if not tool or not os.path.isdir(tool):
    raise SystemExit(
        'jl-uboot-tool not found.\n'
        '  git clone https://github.com/kagaimiq/jl-uboot-tool\n'
        '  set JL_UBOOT_TOOL=<path to that clone>')
sys.path.insert(0, tool)

import scsiio
from scsiio.common import SCSIException  # noqa: F401  (re-exported for tool modules)

_RealSCSIDev = scsiio.SCSIDev
import jldevfind


class DynSCSIDev(_RealSCSIDev):
    """Resolve 'jl:CHIP' to the current JieLi volume on every open attempt."""

    def open(self, path):
        if isinstance(path, str) and path.startswith('jl:'):
            chip = path.split(':', 1)[1].upper()
            real = None
            for d in jldevfind.find_jl_devices():
                if d['name'].split()[0].upper() == chip:
                    real = d['path']
                    break
            if real is None:
                raise OSError('no JieLi %s device found' % chip)
            path = real
        return super().open(path)


scsiio.SCSIDev = DynSCSIDev
import jltech.uboot as _uboot
_uboot.SCSIDev = DynSCSIDev
jldevfind.SCSIDev = DynSCSIDev

rest = sys.argv[1:]
script = 'jluboottool.py'
if rest[:1] == ['--script']:
    script = rest[1]
    rest = rest[2:]

sys.argv = [os.path.join(tool, script)] + rest
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
except SystemExit:
    pass
