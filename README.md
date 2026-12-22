# 百词斩 Ace-1S 墨水屏单词机 → 小说阅读器

把一台百词斩墨水屏单词机（杰理 AC7916AB）改造成**实时文本小说阅读器**，**同时完整保留原厂背单词功能**。

不开机拆焊、不换芯片、不动引导区。所有改动都发生在原厂应用区（bank2）内部，随时可刷回原厂。

> 本项目仅包含**自己的源码与逆向文档**。
> 不含原厂固件、不含字体文件、不含任何书籍内容——那些需要你自己从自己的设备备份。

---

## 成果

| 能力 | 状态 |
| --- | --- |
| 实时文本渲染（非预渲染图片） | ✅ |
| 自造 16×16 字库（7687 字形，绕开原厂私有格式） | ✅ |
| 全书入库（实测 1654 章 / 三卷 LZ4） | ✅ |
| 章节目录跳转 | ✅ |
| 翻页 / 长按快翻 / 全刷清残影 | ✅ |
| **进度持久化**（按卷 + 页，写 flash） | ✅ |
| 书签 | ✅ |
| 与原厂背单词共存 | ✅ |

### 按键

| 设备按键 | 阅读器内 | 开机时 |
| --- | --- | --- |
| 方向键 | 翻页 / 长按快翻 | — |
| 大圆键 | 确认 / 全刷 | 开机键 |
| 小圆键 | 目录 / 返回 | **按住 = 进原厂背单词** |
| 大圆 + 小圆 | 退回原厂 | — |

---

## 硬件

| 部件 | 型号 |
| --- | --- |
| 主控 | 杰理 AC7916AB（WL82 / AC791N），320 MHz，8 MB SDRAM |
| SPI NOR | GigaDevice 16 MB（JEDEC `0xC84018`） |
| SD NAND | 4 GB，FAT（原厂放词书） |
| 墨水屏 | 2.7" 264×176，SSD1680 |
| 其他 | NS4150B 功放、TP4056 充电、750 mAh |

引脚（从原厂固件反推并在真机验证）：

```
墨水屏 SSD1680：SCK PC09, MOSI PC10, CS PC06, DC PC07, RST PC08, BUSY PC05(高=忙)
按键（低有效）：上 PC01, 下 PA07, 左 PH03, 右 PC00, 大圆 PA08, 小圆 PA10
PB01：ADC 按键线（顶部键≈0，音量+≈588，音量-≈693 / 1023）
GPIO 端口 A–H：0x50000 + 0x40×端口号；OUT 0x00, IN 0x04, DIR 0x08(1=输入)
软复位：*(u32*)0x10000 |= 1<<4
```

屏幕装反了，渲染需要 `EPD_FLIP_X | EPD_FLIP_Y`。

---

## 固件结构

```
0x000000  flash 头 32B          ENC 0xFFFF   PID="AC791N_STORY"
0x000020  顶层文件表            ENC 0xFFFF
0x0000C0  uboot.boot_debug      21,476 B
0x0054A4  isd_config.ini        二进制键值流（SDRAM 时序等）
0x006000  ── BANK 1 ──          dir head ENC FFFF / table SFC / payload
0x7F5000  ── BANK 2 ──          ← 设备实际启动这个
0xFE4000  VM / BTIF / PROFILE
0xFEF000  key_mac（设备身份，勿动）
```

- **双 bank**：`dir head[6:8]` 是 tag，bank1=`0x003D`、bank2=`0x003E`，启动 tag 大的那个
- **ENC**：`b ^= key&0xFF`，`key = (key<<1) ^ (key&0x8000 ? 0x1021 : 0)`
- **SFC**：每 32 字节一块，`key = chipkey ^ (rel>>2)`，块内 LFSR 推进
- **CRC16**：0x1021 / init 0（XMODEM）

---

## 三个关键发现

这三点是项目从「反复变砖」走到「稳定运行」的分水岭。

### 1. crt0 会在调用应用前清零约 2 MB SDRAM

```asm
4000188: r3 = 0x41954E0      ← BSS 起始
4000190: r2 = 1,969,916      ← 约 2 MB
4000198: 清零 0x41954E0 .. 0x437651C
40001aa: call app_main        ← 注入点
```

注入的代码或数据若落在这个区间，**会在被调用前被清零成 0**，执行全 0（`nop`）即永久挂死。
把代码放到 `0x4380000` 之上后问题消失。

### 2. 交还原厂必须用尾调用

crt0 在 `call` 返回后会消费 **`r0`**：

```asm
40001b0: r6 = 0x4011F66
40001b6: goto r6
```

若先 `call` 原厂初始化再做自己的事、最后普通 `return`，`r0` 已被覆盖，原厂启动拿到错误返回值。
**正确做法**：让原厂初始化成为函数的最后一条语句，由编译器生成尾跳转：

```asm
439????: r0 = 0x401A152
         {rets, r4} = [sp++]
         goto r0          ← 原厂的返回值直接交回 crt0
```

### 3. 墨水屏驱动过之后再交接原厂会失败（已知限制）

`hal_init + 跳转` 正常；加 `epd_full` 之后原厂会出 logo 再复位。
隔离实验每次只改一个变量，唯一差异是 EPD。

**绕法**：用「大圆 + 小圆」硬件组合退出，而不是软件跳转。

---

## 代码结构

```
src/entry/    注入入口与裸机 HAL
  reader_main.c    入口、模式门控、按键循环、交接
  epd_ssd1680.c    SSD1680 位操作 SPI 驱动
  hal_ram.c        GPIO / 按键去抖 / 看门狗
  flash_wr.c       flash 读写（进度持久化）
  mini_libc.c      memset/memcpy/memcmp/strlen

src/reader/   阅读器（可移植层）
  book_loader.c    字库装载与校验
  text_engine.c    排版引擎（唯一断行实现 te_next_line）
  text_view.c      页表、页码↔字节偏移、渲染
  lz4dec.c         流式 LZ4 解压（4 KB 窗口）
  toc.c            章节目录扫描与导航
  nav.c/nav_draw.c 书签、跳页、菜单

src/linker/reader.ld   链接到 0x4380000
tools/book/            切卷压缩、EPUB 转 TXT、字库生成
tools/build/           构建注入镜像
tools/flash/           Windows 刷机封装
tools/analysis/        反汇编、bank 解码、函数定位
tools/sdk/             杰理 LTO bitcode → 原生对象
```

---

## 构建

需要：

- [杰理 Windows 工具链](http://pkgman.jieliapp.com/s/win-toolchain)（clang 4.0.1 / pi32v2）
- 一份 `bank2` 的原厂 app 解压镜像（**自己从设备备份里解，仓库不提供**）
- Python 3 + `crcmod`、`lz4`

```powershell
# 1. 书籍转帧/切卷
python tools\book\epub2txt.py book.epub book.txt
python tools\book\gen_font8x16.py            # 生成字库
python tools\book\mkbook.py                  # 切卷 + LZ4 + 生成 vols.h（含容量断言）

# 2. 构建镜像
python tools\build\build_app_slot.py
```

构建脚本会断言入口地址、校验解压结果、检查容量是否放进槽位。

---

## 刷机

用 [kagaimiq/jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool)（MIT）作为协议层，
`tools/flash/run_jl.py` 是 Windows 适配层（动态解析 `jl:WL82` 到当前盘符）。

```powershell
# 备份原厂（只读，先做这个！）
python tools\flash\run_jl.py --device jl:WL82 "read 0 0x1000000 backup.bin"

# 刷入
python tools\flash\run_jl.py --device jl:WL82 "write 0 image.bin" "reset"
```

结尾的 `Transfer failed: [WinError 121]` 是**正常的**——`reset` 时设备断开 USB。

---

## 救砖

改固件有风险。真变砖了，用短接法强制进入 ROM 下载模式（实测 10+ 次全部成功）：

```
1. 拆后壳（卡扣，无螺丝）
2. 找 SPI NOR：GigaDevice MD25Q128，SOP8，圆点在左下角
3. 拔电池插头
4. 镊子压住 flash 左侧 pin2(DO) + pin4(GND)，保持短接
5. 保持压着，插回电池
6. 保持 2 秒，松开
7. 设备枚举成 "WL82 UBOOT1.00" 后写回备份
```

**千万不要**短接 pin8(VCC) 与 pin4(GND)——那是电源短路。

---

## 已知限制

- **退出到原厂只能用硬件组合**（大圆+小圆），软件跳转会因墨水屏状态失败
- **SD NAND（4 GB）路线未完成**：杰理 LTO bitcode 已能转成可链接对象、`mount/fopen/fread` 已能编进镜像，但要在注入环境跑起来需整体搬入设备框架 + SD 主控驱动，会和固件里正在跑的 SFC 驱动抢寄存器。详见 `docs/reports/SD_NAND_HANDOFF.md`
- 单卷解压后 ≤ 4.2 MB；单卷压缩后必须放进所在槽位
- 目录翻页较慢（593 章要按 60 次）

---

## 文档

`docs/reports/` 下有完整过程记录：

| 文件 | 内容 |
| --- | --- |
| `FINAL_STATUS.md` | 最终架构、内存布局、修掉的 7 个 bug |
| `SOLUTION_REPORT.md` | 固件格式、加密、CRC 公式、构建与救砖 |
| `REVERSE_ENGINEERING_REPORT.md` | 早期逆向：双 bank、字段、实验矩阵 |
| `M3_DONE.md` | 实时文本阅读器里程碑与 4 个 bug 复盘 |
| `SD_NAND_HANDOFF.md` | SD 路线交接 |
| `USER_GUIDE.md` | 使用说明 |

---

## 致谢

- [kagaimiq/jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool)（MIT）——杰理下载协议
- [amoukyou/momo-gomoku](https://github.com/amoukyou/momo-gomoku)——最早把 Ace-1S 跑起自制程序的尝试，本项目的引脚表和 SRAM 试玩思路来自那里

---

## 说明

本项目用于个人设备的固件研究与自制软件，**不包含也不分发**：

- 原厂固件或其中任何部分
- 字体文件（字库由 `gen_font8x16.py` 在你本机生成）
- 任何书籍内容

请只对自己拥有的设备操作，并先做好完整备份。
