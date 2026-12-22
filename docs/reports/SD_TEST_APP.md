# SD NAND 支线 · 第一步：SDK 最小 app 验证 sd0 + mount

状态（2026-12-07 夜）：**app 已编出、镜像已生成并离线自校验通过；还没碰真机。**
下一步需要授权才动设备。

---

## 1. 这一轮拿到的硬事实（从原厂镜像里挖出来的）

### 1.1 `struct sdmmc_platform_data` 的真实内容

`m4/find_sd_pdata.py` 按 `asm/sdmmc.h` 的字段布局扫 `tmp/app_b1.bin`，
用「`detect_time_interval=250` + `detect_timeout=1000` + `sfr=0x11400`」三连做判别，
**全镜像唯一命中**，基址 `0x4000000`（命中地址 `0x4125AB8`）：

| 字段 | 值 | 含义 |
| --- | --- | --- |
| `port` | `'A'` | SD0 用 **A 组**引脚（不是 B/C/D） |
| `irq` | `17` | `IRQ_SD0_IDX`（`hwi.h`） |
| `data_width` | `4` | **四线** SD 总线 |
| `priority` | `3` | |
| `detect_mode` | `0` | `SD_CMD_DECT`（命令检测，贴片 SD NAND 没有插拔脚，合理） |
| `detect_func` | `NULL` | `SD_CMD_DECT` 分支就是 NULL |
| `detect_time_interval` | `250` | 与 `SD0_PLATFORM_DATA_END()` 一致 |
| `detect_timeout` | `1000` | 同上 |
| `hd_enable` | `0` | |
| `speed` | `40 000 000` | **40 MHz**（不是 SDK 例程常见的 20/24/33 MHz） |
| `sfr` | `0x11400` | `&JL_SD0->CON0` |
| `port_init` | `0x408E526` | 固件里的 `sdmmc_0_port_init`（已用反汇编核对该地址是函数入口） |
| `power` | `0x4093392` | 固件里的 `sd_set_power`（入口 `[--sp]={rets,r6-r4}`，引用全局 `sd_set_power.old_enable`） |

**结论**：`mount("sd0")` 需要的平台参数不再是猜测，`apps/demo/sd_test/include/app_config.h`
里写的 `TCFG_SD_*` 就是这组值。两个固件地址（`0x408E526` / `0x4093392`）
以后如果走「直接调固件实现」的 B 方案，就是入口。

SD NAND 型号：米客方德 `MKDV4GCL-ABB` 4 GB（`momo-gomoku-src/.../NOTES.md`）。

### 1.2 原厂 app 槽格式（已复核，用于本次烧录）

`backup/ace1s_spiflash_16M.bin`（原厂 16 MB 备份）解码：

```
0x6000  dir head            ENC(keystream 种子 0xFFFF, poly 0x1021)
                             off=资源指针  size=整个 app 目录 0x4d14d0   crc ok
0x6020  app_area_head       SFC(chipkey 0xF181, key=chipkey^((addr-0x6020)>>2))
                             off=0x4000120（SDRAM 加载地址）size=0x131eb7  crc ok
0x6040  app.lz4             off=0x120  size=0x131c18                     crc ok
0x6060  cfg_tool.bin        off=0x131d38 size=0x17f                      crc ok
...
0x6140  payload             16 字节头 + 裸 LZ4 块流
                             头 = u32 0, u32 0, u32 0x4000, u32 解压后长度
                             实测解压 = 1 697 960 字节（0x19e8a8），首字节 04 81（跳转指令）
```

`app_area_head.size = 0x120 + app.lz4.size + cfg_tool.size`（实测吻合）。
这条结构性事实决定了下面「只改一个字段」的烧录方式。

---

## 2. 这一轮做出来的东西

### 2.1 新 app：`apps/demo/sd_test/`

最小 SDK 工程（不是把阅读器搬进 SDK，是新写一个只做这件事的 app）：

| 文件 | 作用 |
| --- | --- |
| `include/app_config.h` | 16 MB flash / 8 MB SDRAM + `TCFG_SD_*`（就是 1.1 那组值） |
| `board/wl82/board.c` | uart2 调试口、power、**`{"sd0", &sd_dev_ops, &sd0_data}`** |
| `app_main.c` | 中断表 / 任务表 / `os_task_create(sd_verify_task)` |
| `sd_verify.c` | 测试流程（下节），只读，绝不写卡 |
| `screen.c` + `include/font8x16.h` | 5.8 KB 帧缓冲 + 8×16 ASCII 字（`m4/gen_font8x16.py` 生成） |
| `epd_ssd1680.c/.h`、`epd_hal_sdk.c`、`fb.h` | 从 `novel_reader` 复制，引脚 PC05..PC10 已验证，方向 `FLIP_X|FLIP_Y` |

关键改动只有一个：**`board.c` 的 `device_table` 里没有 sd0 是之前挂不上的直接原因**
（`dev_online("sd0")` 找不到节点，`mount` 必然失败）。现在有了。

### 2.2 app 里跑的顺序（这就是要拿的「调用序列」）

```
hal_epd_init()                                   ← 屏幕通路先活着，出结果靠它
epd_set_orientation(FLIP_X|FLIP_Y)
epd_full(标题帧)                                  ← 第一屏 = 屏幕/驱动正常
sd0_pdata()                                      ← 回显驱动真正拿到的 13 个字段
for : dev_online("sd0")                          ← 触发驱动探测（GPIO/时钟/CMD 检测）
fd = dev_open("sd0", NULL)                       ← sdx_dev_open
dev_ioctl(fd, SD_IOCTL_GET_CLASS, &cls)          ← 卡速率等级
get_sdcard_cid_info(0)                           ← 证明 CMD2/CMD3/CMD9 真跑过
mt = mount("sd0", "storage/sd0", "fat", 32, NULL) ← 块设备 → vfs → fat_Mount/mbr
fmount_exist / mt->part_num / mt->avaliable
fget_physical_total_space / fget_free_space      ← 4 GB 卡应该给出大数
fscan("storage/sd0/C", "-tTXT -r -sn", 3)        ← 原厂词书路径
  └ 0 则退回 fscan("storage/sd0/C", "-r -sn", 3)
fselect(FSEL_FIRST_FILE) → fget_name/flen/fread(16B)
epd_full(结果帧)
```

屏幕 11 行 × 8×16，够放：pdata 回显、online 耗时、open/class/cid、mount 结果、
part/cap、扫描计数、第一条文件名与大小、头 4 字节、`DONE`。

### 2.3 编译（可复现）

`make` 3.80 在这台机器上有两个坑（`%TMP%` 路径 + `$(file)` 语法），
已验证的跑法：

```powershell
$env:TMP='D:\NewProject\jieli-ac79\tmp'; $env:TEMP='D:\NewProject\jieli-ac79\tmp'
$env:PATH='D:\NewProject\jieli-ac79\jl-tc\pi32\bin;C:\Program Files\Git\usr\bin;C:\Program Files\Git\bin;'+$env:PATH
cd D:\NewProject\jieli-ac79\fw-AC79_AIoT_SDK\apps\demo\sd_test\board\wl82
make LINK_AT=0 TOOL_DIR=D:/NewProject/jieli-ac79/jl-tc/pi32/bin MKDIR='mkdir -p' RM='rm -rf' `
     FIXBAT=D:/NewProject/jieli-ac79/tmp/truep.cmd pre_build ../../../../../cpu/wl82/tools/sdk.elf
```

`FIXBAT` 原本要调不存在的 `fixbat.exe`，`truep.cmd` 是空转占位；
**不要跑 `make`（无参数）**——`all` 的最后一步是 `download.bat`，会直接烧机。

产物：`cpu/wl82/tools/sdk.elf`，各段拼出的 `tmp/sdtest_pkg/app.bin` = **283 040 B**。

两个必须记住的编译开关：

- Makefile 里的 `-DCONFIG_SFC_ENABLE` / `-DCONFIG_NO_SDRAM_ENABLE` **已删掉**。
  `sdk_ld.c` 里 `#ifdef CONFIG_SFC_ENABLE` 决定 `.text` 放 `0x2000120`（片内 RAM）还是
  `0x4000120`（SDRAM）。原厂 app 是 `0x4000120`，删掉这两个宏后我们也是 `0x4000120`，
  才能塞进原厂槽位。
- 头文件都放在 `include/` 下（Makefile 只加了一个 `-I apps/demo/sd_test/include`）。

### 2.4 烧录产物：`m4/make_sdtest_patch.py`（现在的正路）

**只替换 app 槽里的 `app.lz4` 载荷**，其余字节（boot、顶层表、cfg_tool、VM、资源包…）不动：

- 基底 = **设备当前那份**（`backup/m4_reader_vol.bin`），不是原厂备份 —— 见 3.2 的原因
- 新载荷 = 16 字节头 + `lz4.block.compress(app.bin)`，按 SFC 方案（rel 0x120）写进 `0x6140`
- **只改一个字段**：`app.lz4` 的 size（`0x14769a` → `0x3d748`），并重封它自己的 CRC16
- 可烧产物 = `tmp/sdtest_patch.bin`：`0x6000..0x44000` 共 62 个扇区
- 同时导出 `tmp/sdtest_image.bin`（16 MB 全图，仅供比对/审阅，不用于烧写）

自校验（脚本自己做，不依赖设备）：

```
payload 反解 → 与 app.bin 逐字节相同（283 040 B）
app.lz4 表项 CRC 重新封好并通过
逐 4 KB 页与基底比对：段内 62/62 扇区变化，段外 0 个变化
```

> 早先那版 `m4/build_sdtest_image.py` 以**原厂备份**为基底、输出整 16 MB 镜像，
> 思路没问题但基底选错了（阅读器把 `cfg_tool.bin` 挪了 `0x15a82`，用原厂表会指错位置），
> 已被 `make_sdtest_patch.py` 取代；它现在只作为一个「从原厂重建」的参考保留。

---

## 3. 动设备的话，烧什么、怎么退

### 3.0 为什么走「只换 app 载荷」而不是 `isd_download.exe`

有两条路：

| 路 | 做法 | 代价 |
| --- | --- | --- |
| A（厂商） | `cpu/wl82/tools/isd_download.exe … -uboot uboot.boot -app app.bin -extend-bin` | 连 uboot / boot_info / isd_config / extend 一起重写，等于整机换固件；`-extend-bin` 还会写 16 MB 全量镜像（那份 `jl_isd_extend.bin` 是上一次 novel_reader 编译留下的，过期） |
| **B（本方案）** | 只把 `app.lz4` 载荷换掉 | 16 MB 里只有 62 个 4 KB 页变化，其余与原厂备份逐页相同 |

选 B 的依据（都是从镜像里读出来的，不是推断）：

- 我们的 `_start = 0x4000120`，`app.bin` 首指令是 `14 94 = goto chip_entry`，与原厂
  `04 81 = goto app_start` 同形；`app_area_head.off = 0x4000120` 正是原地。
- 链接脚本 `sdk_ld_sdram.c` 里 `_ram0_data_lma = text_begin + SIZEOF(.text) + SIZEOF(.data)`，
  即 `.ram0_data` 的**加载位置**紧跟 `.data`，由 app 自己的 startup 搬到 `0x1c00000`。
  所以「整块连续镜像压成 LZ4、解压到 0x4000120」正是 startup 期待的形态
  （`dynamic_data`/`cache_ram_data` 本次都是 0 字节，拼接顺序不影响）。
- 入口处 `wait_if_breakpoint` 那段只做一次 mkey 比较，不匹配就**直接返回**
  （`0x4000150` → `0x4000186`），不是硬校验，不会卡死。
- 原厂 uboot 天天在跑这套解码/解压/跳转，我们只是把载荷换掉，格式完全一致。

**已知的不确定（万一失败也退得回来）**：uboot 是否对整个 app 区做额外校验我们没证实；
若校验失败最可能是黑屏/回到另一分区，不会写坏 SD NAND，退回见 3.3。

### 3.1 先纠正三个容易踩错的点

1. **`tmp\sdtest_pkg\app.bin`（283 KB）不能直接烧。** flash 里的 app 不是裸二进制，
   而是「表项（SFC 加扰 + CRC16）→ 16 字节头 → LZ4 块流」。裸写 app.bin 只会得到一片垃圾。
   可烧的产物是 `tmp/sdtest_patch.bin`（见 3.2），它已经是加扰后的 LZ4 载荷 + 表项。
2. **不是整片 16 MB 重写。** 用 `write <地址> <文件>`（工具内部按 4 KB 只擦写该段），
   所以只动 `0x6000..0x44000` 共 **62 个扇区**。boot、顶层文件表、`cfg_tool.bin`、
   VM/BTIF/PROFILE、`key_mac`、资源包、那三卷书、SD NAND —— 全都不在写入范围内。
3. **这个测试固件没有「退出到原厂」的机制，也不需要。** 它是整体替换 app，不是往原厂 app 里
   注入后跳转，所以不存在「跳回原厂触发交互 logo」那条老问题（那是阅读器注入方案的历史坑）。
   针孔复位 = 重启当前 flash 里的固件，也就是重启这个测试 app。
   **退出 = 把刚才那 62 个扇区写回去**（3.4），一次 253 KB 的写。

SD NAND 侧是**纯只读**，有代码级证据（`sd_verify.c` 里出现的文件系统调用只有
`mount / fmount_exist / fget_*_space / fscan / fselect / fget_name / flen / fread / fclose`，
没有任何 `fwrite / fmk_dir / frename / fdelete / f_format / fmove`）。

### 3.2 烧什么（`m4/make_sdtest_patch.py` 的产物）

```powershell
python m4\make_sdtest_patch.py          # 默认以“设备当前那份”为基底
```

生成的 `tmp/sdtest_patch.bin` = `0x6000..0x44000` 的 253 952 字节，`tmp/sdtest_patch.json`
记录了地址/长度/sha256/基底 sha256。脚本自带三重自校验：

- 载荷反解 → 与 `app.bin` 逐字节相同
- `app.lz4` 表项 CRC 重新封好
- 与基底逐 4 KB 比对：**段内 62 个扇区全变，段外 0 个扇区变化**

基底为什么是 `backup/m4_reader_vol.bin`（设备现状）而不是原厂备份：阅读器注入时把
`cfg_tool.bin` 往后挪了 `0x15a82`，用原厂基底算出来的表会指到错的地方。
所以基底必须与设备实际内容一致 —— 这一步由 3.3 的第 2 条强制核对。

### 3.3 明天照这个顺序做

```powershell
# 1) 设备开机插 USB，确认在下载模式能看到
python m4\sd_device.py find

# 2) 只读全量备份：读两遍、比大小、比 sha256，通过才落盘
python m4\sd_device.py backup --out backup\ace1s_pre_sdtest_16M.bin `
       --expect momo-gomoku-src\momo-gomoku-main\backup\m4_reader_vol.bin
#    → 报告 "two reads identical" + size OK + sha256
#    → 若与 --expect 不一致，脚本会直接给出改用这份 dump 当基底的命令

# 3) 生成/复核补丁（第 2 步若提示基底不符，就用 --base 指到新 dump）
python m4\make_sdtest_patch.py
type tmp\sdtest_patch.json

# 4) 写 + 回读校验（写之前自动把这 62 个扇区先读出来存成 tmp\sdtest_prespan.bin）
python m4\sd_device.py write-patch
#    内置护栏：写入前先确认这 62 个扇区与基底一致，不一致就拒绝写
#    写完立刻回读比对，不一致会报 MISMATCH 并停下（此时别 reset，先 restore）

# 5) 冷启动看屏：拔电池再上电（避免软复位残留）
```

### 3.4 怎么退（三种粒度，都是一条命令）

```powershell
# 最快：只把这 62 个扇区写回（写之前自动存的那份）
python m4\sd_device.py restore --image tmp\sdtest_prespan.bin --at 0x6000 --len 0x3E000

# 回到阅读器版
python m4\sd_device.py restore --image momo-gomoku-src\momo-gomoku-main\backup\m4_reader_vol.bin --at 0x6000 --len 0x3E000

# 回到原厂（整片，兜底）
python m4\sd_device.py restore --image momo-gomoku-src\momo-gomoku-main\backup\ace1s_spiflash_16M.bin --full
```

`restore` 同样会回读比对。进下载模式：正常开机后 USB 上出现 `WL82 UDISK`，发任意
JL loader v2 命令（FC 0A）即重启进 ROM 下载模式（`WL82 UBOOT1.00`）；
侧边**针孔硬件复位键**是最后的保险，`reset` 命令不灵时拔电池。

### 3.5 看结果

开机会先刷出一屏 `SD0 SD-NAND TEST`（证明屏活着），随后几屏是逐段结果，
最后一屏停在结果上不退出。期望看到：

```
pd A irq17 dw4 40M
online 1 <t>ms
open 1  class <n>
cid <PNM> mid<xx>
mount 1
exist1 part<...> av1
cap<rt> <raw>/<hex>
free<rf> <kb>KB
scanTXT <n>
nm...... len<..>
sz<..> rd16 <..>
DONE
```

判读：

| 现象 | 说明 | 下一步 |
| --- | --- | --- |
| `online 0 3000ms` | 驱动探测失败 | A 组引脚/时钟/供电，或 `detect_mode` 要改成 `SD_CLK_DECT` |
| `online 1` 但 `open 0` | 探测过、打开失败 | 看 `port_init` 的 mode 分支（`sd_gpio_init_*` 跳表） |
| `mount 0` | SD 通了但 FAT 没挂上 | 分区表/卷标，`f_format` **不许用**（会毁词书） |
| `scanTXT 0` 而 `scanANY>0` | 词书不是 .txt | 用 `scanANY` 的名字头几字节判断真实后缀 |
| 一屏都不出 | app 没跑起来 | 先退回，再查 `0x4000120` 首字节是否 `04 81` 那种跳转 |

---

## 4. 拿到结果之后

| 结果 | 结论 / 下一步 |
| --- | --- |
| mount 通 | 记下 `online` 耗时、`class`、`cap`、真文件名；这组数就是往注入环境搬的验收标准 |
| mount 通但慢（>1 s） | 可能是 `SD_CMD_DECT` 每 250 ms 轮询；注入环境里要考虑别让它阻塞按键 |
| 只在有 OS 时通 | 说明依赖信号量/延时/中断；注入环境必须补 `jiffies` + 定时器 + 中断向量（不是补驱动） |
| 完全通不了 | 才考虑 C 方案（自己实现 SD+FAT）；先把 A 组的 6 根脚用示波器/万用表确认 |

---

## 5. 雷区（照旧）

- `backup/reader_bank1_bss.bin`、bank1 资源包：不动。
- `f_format` 永远不碰 `sd0`（原厂词书在里面）。
- 测试 app 只读：`fopen(..., "r")`、`fscan`、`fread`；没有任何 `fwrite` / `fmk_dir` / `frename`。
- `make` 无参数 = 烧机；只用上面那条 `pre_build … sdk.elf`。
- 调试口 uart2 tx 用的是 **PC00**，而 PC00 在真机上是「右」键。本测试 app 不读按键，
  只会在 `printf` 时短暂占用；谁要接串口就接，别在按键测试时接。

---

## 6. 操作记录（2026-12-08 17:2x–17:3x）

| 步骤 | 结果 |
| --- | --- |
| `find` | `WL82 UDISK (1.00) @ \\.\HardDiskVolume8` → 读取时自动切到 `WL82 UBOOT1.00` |
| 全量备份（两遍） | 16 777 216 B，`sha256 = 2812b760d1397ea4bcc66e9608ae0e1ba6c3cb06faaa221703dff4cef6da8fe8`，两遍一致，29.0 s + 26.9 s |
| 与 `m4_reader_vol.bin` 比对 | 只差 8 个扇区：`0xccd000..0xcd1000`（阅读器进度环/书签）、`0xfe4000/0xfe5000/0xfe8000`（VM）；**app 槽 0 处不同** |
| 基准选择 | 改用 `backup\ace1s_pre_sdtest_16M.bin` 作基底重算；`patch_sha256` 与基于 `m4_reader_vol` 时**完全相同**（`c71f5893…`），反证 app 槽没被运行时数据污染 |
| `write-patch --no-reset` | 护栏通过（段内与基底一致）→ 写 2.2 s → 回读**完全一致**；预设回退文件 `tmp/sdtest_prespan.bin`（`sha256 61cc2483…`） |
| 写后全片 `footprint` | 全 16 MB 只有 **62 个扇区**变化，全部落在 `0x6000..0x44000`，段外 **0** 个；段内字节与补丁完全相同 |
| chip / flash | chip key `0xF181`，JEDEC `0xC84018`（GigaDevice 16 MB），SPI NOR on SPI0 |

`reset` 命令在这一代 loader 上不可靠（一次 `WinError 121`，之后设备不枚举 USB）——
所以写入后**不做软复位**，直接拔电池冷启动，这也是避免外设残留的正确做法。