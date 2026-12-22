# 百词斩 Ace-1S 墨水屏单词机 → 实时文本小说阅读器

把一台百词斩墨水屏单词机（杰理 AC7916AB）改造成**实时文本小说阅读器**，**同时完整保留原厂背单词功能**。

不开机拆焊、不换芯片、不动引导区。所有改动都局限在原厂应用区内部，随时可刷回原厂。

> 本项目仅包含**自己的源码与逆向文档**。
> 不含原厂固件、不含字体文件、不含任何书籍内容——那些需要你自己从自己的设备备份。

**📖 想动手改？看 [操作手册（详细版）](docs/OPERATIONS.md)** —— 每一步都写了敲什么、看到什么算成功、失败怎么办。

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

## 按键

**默认进原厂背单词。** 阅读器只在开机时按组合键才进。

| 操作 | 结果 |
| --- | --- |
| 插电池 / 普通开机 / 待机唤醒 | **原厂背单词** |
| **开机时同时按住大圆 + 小圆**（约 0.3 秒） | **进阅读器** |

进入阅读器之后：

| 按键 | 作用 |
| --- | --- |
| 右 / 下 | 下一页 |
| 左 / 上 | 上一页 |
| 按住方向键约 0.4 秒 | 快翻，每次 40 页，按住连续跳 |
| 短按大圆 | 整屏全刷（清残影） |
| **长按大圆约 0.6 秒** | **打开章节目录** |
| 短按小圆 | 保存进度，复位回原厂 |

章节目录里：上下逐章、左右跳 10 章、短按大圆跳到该章首页、**长按大圆存书签**、小圆返回。

> 大圆本身就是电源键，所以"大圆 + 小圆"会让 PMU 复位芯片；复位后两键仍按着，
> 固件在开机 2.5 秒窗口内检测到这个组合，才把控制权交给阅读器。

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
SFC flash 控制器：0x40200（CON / BAUD / CODE 0x40208 / BASE_ADR）
P33 串行总线：CON 0x13E08, BUF 0x13E0C
```

屏幕装反了，渲染需要 `EPD_FLIP_X | EPD_FLIP_Y`（`epd_set_orientation(3)`）。

---

## 固件结构

```
0x000000  flash 头 32B          ENC 0xFFFF   PID="AC791N_STORY"   ← 绝对不要写
0x000020  顶层文件表            ENC 0xFFFF
0x0000C0  uboot.boot_debug      21,476 B
0x0054A4  isd_config.ini        二进制键值流（SDRAM 时序等）
0x006000  ── BANK 1 ──          ← 最终版固件在这里
          dir head (ENC) / table (SFC) / payload @0x6140
0x006F8000  字库 font16.bin      284,451 B
0x007F6000  vol0  ≤ 2,400,000 B
0x007F5000  ── BANK 2 ──        原厂备份区，改造后闲置
0x00A3C000  vol1  ≤ 2,400,000 B
0x00CCD000  阅读进度（4 扇区环）
0x00CD1000  书签
0x00CD2000  vol2  ≤ 3,219,456 B
0x00FE4000  VM / BTIF / PROFILE  ← 不要动
0xFEF000  key_mac（设备身份）    ← 不要动
```

- **双 bank**：`dir head[6:8]` 是 tag，**tag 大的那个被启动**
- **ENC**：`b ^= key&0xFF`，`key = (key<<1) ^ (key&0x8000 ? 0x1021 : 0)`
- **SFC**：每 32 字节一块，`key = chipkey ^ (rel>>2)`，块内 LFSR 推进
- **CRC16**：`0x1021` / init 0（XMODEM）

书能放进去又不影响背单词，是因为借用的全是**原厂不用的空间**：字库区、闲置的 bank2、
以及进度区之后的空白。原厂资源包、VM、key_mac 一个字节没动。

### SDRAM

```
0x41AA7C0 – 0x438C7C0   crt0 会清零这一段（约 1.9 MB）
0x4390000               阅读器代码 + .data + .bss   ← 必须在这条线之上
0x43C0000               页表
0x4400000               字库
0x4450000               文本窗口（当前卷解压到这里）
0x4800000               SDRAM 上界
```

---

## 三个关键发现

这三点是项目从「反复变砖」走到「稳定运行」的分水岭，值得单独立出来。

### 1. crt0 会在调用应用前清零约 2 MB SDRAM

```asm
4000188: r3 = 0x41AA7C0      ← 清零起点（bank1）
4000190: r2 = 1,9xx,xxx      ← 长度
4000198: 逐字清零
40001aa: call app_main        ← 注入点
```

注入的代码或数据若落在这段里，**会在被调用前被清零成 0**，执行全 0（`nop`）即永久挂死。
现象是屏幕无反应、USB 也不枚举。把代码放到 `0x4390000` 之上后问题消失。

### 2. 交还原厂必须用 `goto`，不能用 `return`

crt0 在 `call` 返回后会消费 **`r0`**：

```asm
40001b0: r6 = 0x4011F66
40001b6: goto r6
```

若先 `call` 原厂初始化、做完自己的事再普通 `return`，`r0` 已被覆盖，
原厂启动拿到错误返回值就起不来。

**正确做法**（见 `src/reader/reader_vol.c` 的 `stock_jump()`）：

```asm
r0 = <CRT0_SP>       ; 恢复原始栈指针
sp = r0
r0 = <CRT0_RET_ADDR> ; 恢复返回地址
rets = r0
r0 = <STOCK_INIT>    ; 原厂初始化地址
goto r0              ; 尾跳转，返回值直接交回 crt0
```

### 3. "怎么存"必须匹配"怎么读"

固件用**裸 SPI（命令 0x03）读 flash**，不解任何扰码。
所以字库和书卷必须**明文原样**存，不能像 payload 那样套 SFC 加密。
套了加密就会读出乱码 → CRC 不符 → 装载失败 → 整屏全黑。

同理，字库生成的行序必须和渲染、帧缓冲、面板三方一致：
**MSB 优先，byte0 = 左半**（`struct.pack('>H', row)`，不是 `'<H'`）。

---

## 代码结构

```
src/entry/    注入入口与裸机 HAL
  reader_vol.c     分卷阅读器入口：按键循环、换卷、进度、交接
  epd_ssd1680.c    SSD1680 位操作 SPI 驱动
  hal_ram.c        GPIO / 按键去抖 / 看门狗
  flash_wr.c       SPI-NOR 读写（进度持久化，直接操作 SFC 寄存器）
  mini_libc.c      memset/memcpy/memcmp/strlen

src/reader/   阅读器（可移植层）
  book_loader.c    字库装载与校验
  text_engine.c    排版引擎（唯一断行实现 te_next_line）
  text_view.c      页表、页码↔字节偏移、渲染
  lz4dec.c         流式 LZ4 解压（4 KB 窗口）
  toc.c            章节目录扫描与导航
  nav.c/nav_draw.c 书签、跳页、文字绘制

src/linker/reader.ld   链接到 0x4390000
tools/book/            EPUB 转 TXT、字库生成、切卷压缩
tools/build/           构建注入镜像、重算 CRC
tools/flash/           分块刷写、回读校验、整片备份、Windows 封装
tools/analysis/        反汇编、bank 解码、函数定位
tools/sdk/             杰理 LTO bitcode → 原生对象
docs/OPERATIONS.md     详细操作手册
docs/reports/          各阶段过程记录
```

---

## 快速开始

**完整步骤见 [操作手册](docs/OPERATIONS.md)。** 这里是压缩版：

### 1. 先备份（最重要，别跳过）

```powershell
# 让设备进下载模式（run_jl 会自动触发，看到 WL82 UBOOT1.00 即成）
python tools\flash\run_jl.py --device jl:WL82 "read 0 0x1000000 backup.bin"
```

### 2. 做书

```powershell
python tools\book\epub2txt.py 书.epub book.txt
python tools\book\mkfont16.py                  # 字库，只要不换字体做一次就行
python tools\book\mkbook.py book.txt           # 切卷 + 压缩，看到 FITS 才算成功
```

### 3. 编译镜像

```powershell
$env:TESTIMG='1'; $env:TESTENTRY='reader_vol.c'; $env:VOLUMES='1'
python tools\build\build_inject_bank1.py 1 reader.bin
```

### 4. 烧录

```powershell
python tools\flash\flash_chunks.py reader.bin     # 1 MB 一块擦写
python tools\flash\repair_flash.py reader.bin     # 回读校验，看到 done=0 才算好
# reset 经常不生效，拔电池再插回最稳
```

> 所有脚本里的路径都写死成原作者的工作目录，**跑之前先改脚本开头的常量**。

---

## 刷机通道

用 [kagaimiq/jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool)（MIT）作为协议层，
`tools/flash/run_jl.py` 是 Windows 适配层（动态解析 `jl:WL82` 到当前盘符）。

```powershell
python tools\flash\run_jl.py --device jl:WL82 "write 0 image.bin" "reset"
```

结尾的 `Transfer failed: [WinError 121]` 是**正常的**——`reset` 时设备断开 USB，工具收不到回应。
实际复位已经执行了。

---

## 救砖

改固件有风险。真变砖了（屏幕无反应 + USB 不枚举），用短接法强制进入 ROM 下载模式
（实战 10+ 次，100% 成功）：

```
1. 拆后壳（卡扣，无螺丝，从底部缝隙撬）
2. 找 SPI NOR：GigaDevice MD25Q128，SOP8，圆点在左下角
3. 拔电池插头
4. 镊子压住 flash 左侧 pin2(DO) + pin4(GND)，保持短接
5. 保持压着，插回电池
6. 保持 2 秒，松开
7. 设备枚举成 "WL82 UBOOT1.00" 后写回备份
```

**千万不要**短接 pin8(VCC) 与 pin4(GND)——那是电源短路。

**短接也救不了的情况只有两种**：引导区（`0x0 – 0x6000`）被改坏，或硬件损坏。
所以：**永远只写 `0x6000` 之后的部分。**

---

## 已知限制

- **退出阅读器走"硬复位 + 冷启动直跳原厂"这条干净路径**；运行时直接把控制权交给原厂会失败
  （原厂出 logo 后重启回阅读器）。隔离实验定位到"驱动过墨水屏之后再交接"，具体机制未查明，已用复位规避。
- **SD NAND（4 GB）路线未完成**：杰理 LTO bitcode 已能转成可链接对象、`mount/fopen/fread`
  已能编进镜像，但要在注入环境跑起来需整体搬入设备框架 + SD 主控驱动，
  会和固件里正在跑的 SFC 驱动抢同一套寄存器。详见 [SD_NAND_HANDOFF.md](docs/reports/SD_NAND_HANDOFF.md)。
- 单卷解压后 ≤ 3.6 MB；单卷压缩后必须放得进槽位
- 目录翻页较慢（593 章要按 60 次）
- 没有字号 / 行距 / 夜间模式设置（固定 16×16 字、每页 8 行）

---

## 文档

| 文件 | 内容 |
| --- | --- |
| **[docs/OPERATIONS.md](docs/OPERATIONS.md)** | **详细操作手册：备份、做书、编译、烧录、救砖、排查** |
| [docs/reports/FINAL_STATUS.md](docs/reports/FINAL_STATUS.md) | 最终架构、内存布局、修掉的 7 个 bug |
| [docs/reports/SOLUTION_REPORT.md](docs/reports/SOLUTION_REPORT.md) | 固件格式、加密、CRC 公式、构建与救砖 |
| [docs/reports/REVERSE_ENGINEERING_REPORT.md](docs/reports/REVERSE_ENGINEERING_REPORT.md) | 早期逆向：双 bank、字段、实验矩阵 |
| [docs/reports/M3_DONE.md](docs/reports/M3_DONE.md) | 实时文本阅读器里程碑与 4 个 bug 复盘 |
| [docs/reports/SD_NAND_HANDOFF.md](docs/reports/SD_NAND_HANDOFF.md) | SD 路线交接 |
| [docs/reports/USER_GUIDE.md](docs/reports/USER_GUIDE.md) | 早期使用说明（书与按键以本文件为准） |

---

## 致谢

- [kagaimiq/jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool)（MIT）——杰理下载协议
- [amoukyou/momo-gomoku](https://github.com/amoukyou/momo-gomoku)——最早把 Ace-1S 跑起自制程序的尝试，
  本项目的引脚表和 SRAM 试玩思路来自那里

---

## 说明

本项目用于个人设备的固件研究与自制软件，**不包含也不分发**：

- 原厂固件或其中任何部分
- 字体文件（字库由 `tools/book/mkfont16.py` 在你本机生成）
- 任何书籍内容

请只对自己拥有的设备操作，并**先做好完整备份**。

---

## AI 声明

这个项目是一次人机协作的逆向工程实践，说清楚各自做了什么：

**AI 参与的部分**

- 固件格式分析：双 bank 结构、ENC/SFC 加密、CRC 字段范围的推导
- 反汇编与代码阅读（pi32v2），以及 `crt0` 清零区和尾调用交接这两个关键结论的定位
- 阅读器代码：排版引擎、页表、流式 LZ4、目录、书签、进度持久化
- 构建脚本、刷机封装、镜像校验逻辑
- 本仓库全部文档的撰写与整理

**人做的部分**

- 全部真机操作：拆壳、短接 flash、进下载模式、烧录、救砖（10+ 次）
- 按键手感、翻页速度、残影程度这些只能上手判断的取舍
- 判断哪条路值得继续、哪条路放弃
- 对 AI 给出的地址和参数做实测验证

**要注意的地方**

- AI 会产生**看起来合理但实际错误**的地址、寄存器值和结论。
  这个项目里有多次"分析得头头是道、烧上去就变砖"的经历，
  所以构建脚本里才塞了入口地址断言、解压结果比对、CRC 全量校验这些强制检查。
- 文档里的数字（地址、大小、CRC）都尽量标了来源，
  但**没有任何一处能替代你自己在设备上的验证**。
- 代码按 MIT 协议「按原样」提供，不含任何担保。
  刷坏了、数据丢了、设备废了，责任在使用者。

**一句话**：AI 负责把能读的都读出来、能写的都写出来；
要不要按下那个烧录键，是你的决定。
