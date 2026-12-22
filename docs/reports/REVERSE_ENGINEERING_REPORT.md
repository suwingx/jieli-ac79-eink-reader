# Ace-1S 固件逆向 —— 完整发现记录

日期：2026-12-06

## 一、设备与固件基础

| 项目 | 值 |
| --- | --- |
| 主控 | 杰理 AC7916AB（WL82 / AC791N），320MHz，8MB SDRAM |
| SPI NOR | GigaDevice 16MB，ID `0xC84018` |
| SD NAND | 4GB，FAT，原厂存词书 |
| 墨水屏 | 2.7" 264×176，SSD1680 |
| chipkey | `0xF181`（每颗芯片不同） |
| 原厂版本 | AC7916AB_1V5.8.1 |

## 二、Flash 布局（双 Bank）

```
0x000000  flash 头 32B           ENC 0xFFFF   PID="AC791N_STORY"
0x000020  顶层文件表             ENC 0xFFFF
0x0000C0  uboot.boot_debug       21,476 B
0x0054A4  isd_config.ini（二进制键值流）
0x006000  ── BANK 1 ──
          dir head               ENC 0xFFFF
          table @0x6020          SFC (chipkey)
          payload @0x6140
          应用区长度 0x4d14d0
0x7F5000  ── BANK 2 ──            ← 设备实际启动这个
          dir head               ENC 0xFFFF
          table @0x7F5020        SFC
          payload @0x7F5140
          应用区长度 0x4d7af8
0xFE4000  VM    0x8000
0xFEC000  BTIF  0x1000
0xFED000  PROFILE 0x1000
0xFEF000  key_mac 0x1000（设备身份，务必保留）
```

**Bank 选择规则**：`dir head [6:8]` 是 tag，bank1=`0x003D`、bank2=`0x003E`，
设备启动 **tag 更大的 bank2**。改 bank1 不影响运行。

## 三、加密与校验（已确认）

- **ENC**：16 位密钥，每字节 `b ^= key & 0xFF`，然后 `key = (key<<1) ^ (key&0x8000 ? 0x1021 : 0)`
- **SFC**：每 32 字节一块，密钥 `chipkey ^ (rel>>2)`，块内 LFSR 连续推进
- **CRC16**：多项式 0x1021，初值 0（XMODEM）

### 已确认的字段公式（两 bank 自检通过）

| 字段 | 公式 |
| --- | --- |
| 所有头 CRC `[0:2]` | `crc16(entry[2:32])` |
| `app.lz4` dcrc `[2:4]` | `crc16(明文 LZ4 流)` |
| `app_area_head` dcrc `[2:4]` | `crc16(明文区 rel 0x20 .. cfg_tool 末尾)` |

### 未破解的字段

`dir head [2:4]` 与 `[4:6]`：

```
bank1: 0x1299 / 0x87BE
bank2: 0x877B / 0x807E
```

已穷举未命中：CRC16（0x1021/0x8005/0x3D65/0x8BB7/0xA097 × init 0/FFFF/1D0F ×
正反）、CRC32、Adler32、Fletcher16、字节和、字和、XOR、MD5/SHA1/SHA256 截断，
覆盖范围试过：解密区、密文区、解压镜像全量、各种前缀/偏移。

## 四、注入实验结论（关键）

| 实验 | 结果 | 结论 |
| --- | --- | --- |
| bank1 改 9 字节字符串 | ✅ 启动正常 | 改 bank1 无影响（设备启动 bank2） |
| bank2 原样重打包（内容不变、压缩流变） | ✅ 启动正常 | **LZ4 流格式兼容；`[2:4]/[4:6]` 不被校验** |
| bank2 填充到 2.1MB（内容不变、尺寸变） | ✅ 启动正常 | **尺寸不是问题** |
| bank2 改 14 字节（call + stub） | ❌ 卡死 | **解压内容变化导致校验失败** |
| 拦截 crt0 的 call 到外部代码 | ❌ 卡死 | 同上 |

**核心矛盾**：重打包（改动存储字节）通过，但改动解压内容失败 → 校验覆盖解压后镜像，
且算法未知。

## 五、硬件接口（已验证）

```
墨水屏 SSD1680：SCK PC09, MOSI PC10, CS PC06, DC PC07, RST PC08, BUSY PC05(高=忙)
按键（低有效）：上 PC01, 下 PA07, 左 PH03, 右 PC00, 大圆 PA08, 小圆 PA10
PB01：ADC 按键线（顶部键≈0, 音量+≈588, 音量-≈693 / 1023）
GPIO 寄存器：端口 A–H 在 0x50000 + 0x40×端口号；OUT 0x00, IN 0x04, DIR 0x08(1=输入)
软复位：*(u32*)0x10000 |= 1<<4
```

## 六、救砖流程（实战验证 7 次，100% 成功）

```
1. 拆后壳（卡扣，无螺丝）
2. 找 SPI NOR：GigaDevice MD25Q128，SOP8 长条，pin1 在左下角
3. 拔电池插头
4. 镊子压住 flash 左侧 pin2(DO) + pin4(GND)，保持短接
5. 保持压着，插回电池
6. 保持 2 秒，松开
7. 设备枚举 "WL82 UBOOT1.00"
8. jlwin\restore.ps1  或：
   python jlwin\run_jl.py --device jl:WL82 "write 0 backup\ace1s_spiflash_16M.bin" "reset"
```

侧针孔复位键：机身侧面白色小键，按住 2-3 秒彻底复位。

## 七、工具链

- 杰理 Windows 工具链：`D:\NewProject\jieli-ac79\jl-tc\pi32`（clang 4.0.1, pi32v2）
- 头文件：`jl-tc\pi32\pi32v2-include`
- SDK：`D:\NewProject\jieli-ac79\fw-AC79_AIoT_SDK`
- 构建：`jlwin\sdk_build.ps1 -BoardDir <path>`（需 `LINK_AT=0`、TMP 指向工作区）
- 反汇编：`dis.py <bin> <load_addr> <start> <stop>`（汇编 .incbin 包装成 ELF）

## 八、下一步方向

1. **反汇编 `uboot.boot_debug`**（21KB，已解出）寻找 `[2:4]/[4:6]` 的校验算法
2. 检查 app 内部是否有自校验代码
3. 或放弃改 app，使用已验证的 **SRAM 阅读器**（零风险，每次 USB 加载）