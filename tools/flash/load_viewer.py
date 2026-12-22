#!/usr/bin/env python3
"""Load the SRAM frame viewer + a block of pages into the Ace-1S over USB and run it.

Nothing is written to flash. Pages go to FRAME_BASE, code to CODE_BASE, then the
ROM jumps to the code with arg = orientation | (page_count << 2).

usage: python jlwin/load_viewer.py <viewer.bin> <frames.bin> <page_count> [orientation=3]
Run from an elevated terminal if SCSI pass-through is denied. Power the device on
first (long-press the big round key); it enumerates as WL82 UDISK.
"""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
tool = os.path.abspath(os.path.join(here, '..', 'third_party', 'jl-uboot-tool'))
sys.path.insert(0, tool)

import scsiio
import jldevfind

_Real = scsiio.SCSIDev


class Dyn(_Real):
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


scsiio.SCSIDev = Dyn
import jltech.uboot as uboot
uboot.SCSIDev = Dyn
jldevfind.SCSIDev = Dyn

from jltech.uboot import JL_MSCDevice, JL_UBOOT
from jltech.cipher import jl_crc_cipher, cipher_bytes

FRAME_BASE = 0x1c80000
CODE_BASE = 0x1c02000


def write_blob(ub, addr, data):
    for i in range(0, len(data), 512):
        block = data[i:i + 512]
        ub.mem_write(addr, cipher_bytes(jl_crc_cipher, block))
        addr += len(block)


def main():
    code_path, frames_path, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
    orient = int(sys.argv[4]) if len(sys.argv) > 4 else 3
    arg = orient | (count << 2)

    code = open(code_path, 'rb').read()
    frames = open(frames_path, 'rb').read()
    expect = count * 5808
    if len(frames) < expect:
        sys.exit('frames file too small: %d < %d' % (len(frames), expect))
    frames = frames[:expect]

    with JL_MSCDevice('jl:WL82') as dev:
        ub = JL_UBOOT(dev.dev)
        print('loading %d pages (%d bytes) at %#x ...' % (count, len(frames), FRAME_BASE))
        write_blob(ub, FRAME_BASE, frames)
        print('loading code (%d bytes) at %#x, arg=%#x ...' % (len(code), CODE_BASE, arg))
        write_blob(ub, CODE_BASE, code)
        try:
            ub.mem_jump(CODE_BASE, arg)
        except Exception as e:
            print('jump timed out (normal - the viewer never returns):', e)
    print('done. Keys: left/up=prev, right/down=next, big round=refresh, small round=exit to stock.')


if __name__ == '__main__':
    main()