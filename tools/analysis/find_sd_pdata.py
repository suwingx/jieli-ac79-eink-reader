#!/usr/bin/env python3
"""Locate struct sdmmc_platform_data inside a stock firmware image.

Layout (pi32v2, 32-bit, natural alignment) per
include_lib/driver/cpu/wl82/asm/sdmmc.h:

  +0  char port                    'A'..'D'  (TCFG_SD_PORTS)
  +1  u8   irq                     IRQ_SD0_IDX = 17
  +2  u8   data_width              1 or 4
  +3  u8   priority
  +4  u8   detect_mode             SD_CMD_DECT=0 SD_CLK_DECT=1 SD_IO_DECT=2
  +5  u8   detect_io
  +6  u8   detect_io_level
  +7  u8   detect_time_interval    250 (SD0_PLATFORM_DATA_END)
  +8  u16  detect_timeout          1000
  +10 u8   hd_enable
  +12 u32  speed
  +16 u32 *sfr                     &JL_SD0->CON0 = 0x11400 (SD1: 0x11500)
  +20 ptr  detect_func
  +24 ptr  port_init
  +28 ptr  power

The (0xFA, 1000, 0x11400) triple is the discriminator.
"""
import struct
import sys

APP_BASE = 0x4000000          # entry seen in sdk_build.log


def u32(b, i):
    return struct.unpack_from('<I', b, i)[0]


def u16(b, i):
    return struct.unpack_from('<H', b, i)[0]


def hits(buf, base, sfr_values, strict=True):
    out = []
    n = len(buf) - 32
    for i in range(n):
        if u32(buf, i + 16) not in sfr_values:
            continue
        if strict:
            if buf[i + 7] != 0xFA:
                continue
            if u16(buf, i + 8) != 1000:
                continue
        port = chr(buf[i]) if 32 <= buf[i] < 127 else '.'
        out.append(dict(
            off=i,
            vaddr=base + i,
            port=port,
            port_raw=buf[i],
            irq=buf[i + 1],
            data_width=buf[i + 2],
            priority=buf[i + 3],
            detect_mode=buf[i + 4],
            detect_io=buf[i + 5],
            detect_io_level=buf[i + 6],
            detect_time_interval=buf[i + 7],
            detect_timeout=u16(buf, i + 8),
            hd_enable=buf[i + 10],
            speed=u32(buf, i + 12),
            sfr=u32(buf, i + 16),
            detect_func=u32(buf, i + 20),
            port_init=u32(buf, i + 24),
            power=u32(buf, i + 28),
        ))
    return out


def show(path, base):
    buf = open(path, 'rb').read()
    print(f'== {path}  size=0x{len(buf):X} base=0x{base:X}')
    for sfr, label in ((0x11400, 'SD0'), (0x11500, 'SD1')):
        h = hits(buf, base, (sfr,), strict=True)
        print(f'-- {label}: {len(h)} strict hit(s)')
        for d in h:
            print('   off=0x{off:X} vaddr=0x{vaddr:X} port={port!r} irq={irq} '
                  'dw={data_width} prio={priority} det={detect_mode} det_io={detect_io} '
                  'det_lvl={detect_io_level} intv={detect_time_interval} '
                  'to={detect_timeout} hd={hd_enable} speed={speed}'
                  .format(**d))
            print('        sfr=0x{sfr:X} detect_func=0x{detect_func:X} '
                  'port_init=0x{port_init:X} power=0x{power:X}'.format(**d))
    return buf


if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else r'D:\NewProject\jieli-ac79\tmp\app_b1.bin'
    base = int(sys.argv[2], 0) if len(sys.argv) > 2 else APP_BASE
    show(path, base)