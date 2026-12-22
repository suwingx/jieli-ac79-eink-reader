# Ace-1S 固件改造 —— 成功方案记录

日期：2026-12-06
状态：**成功，已上机验证**。原厂固件已被改造为「墨水屏小说阅读器 + 原厂背单词」共存，
阅读进度记忆已在真机跑通（翻页 → 针孔重启 → 停回原页）。

---

## 一、最终可用方案

### 刷入后行为

| 操作 | 结果 |
| --- | --- |
| 开机不按键 | 显示上次读到的页（首次为第 1 页），进入阅读器 |
| 开机按住小圆键 | 进入原厂背单词界面 |
| 阅读器：右键/下键 | 下一页 |
| 阅读器：左键/上键 | 上一页 |
| 阅读器：长按方向键 | 每次跳 40 页 |
| 阅读器：大圆键 | 全刷清残影 |
| 阅读器：小圆键 | 记住页号，交还原厂应用 |

### 关键参数

| 项目 | 值 |
| --- | --- |
| 注入目标 | bank2（`0x7F5000`），设备启动的 bank |
| 修改点 | crt0 在 `0x40001AA` 的 `call` |
| reader 代码 | `0x4380000` |
| 帧数据 | `0x43A0000` |
| 当前容量 | 500 页（2.77MB 帧，压缩后固件 2.14MB） |
| 槽位上限 | `0x4d7af8` = 4.84MB |
| 进度扇区 | `0xCCD000` 起 4×4KB（bank2 槽位之后、VM 区之前的空洞） |

---

## 二、两个决定性发现

### 1. crt0 会清零约 2MB SDRAM

bank2 的 crt0：

```asm
4000188: r3 = 0x41954E0        ← BSS 起始
4000190: r2 = 1,969,916        ← 约 2MB
4000198: 清零 0x41954E0 .. 0x437651C
40001aa: call app_main          ← 注入点
```

**任何放在 `0x41954E0–0x437651C` 之间的代码或数据，都会在被调用前清零**，
执行全 0（nop）就永久挂死。

这是之前**所有注入尝试失败的真正原因**——不是校验、不是加密、不是尺寸问题。
把代码移到 `0x4380000`（清零区之上）后立刻成功。

### 2. hand-back 必须用尾调用

crt0 在 `call` 返回后会使用 **`r0`** 继续：

```asm
40001b0: r6 = 0x4011F66
40001b6: goto r6
```

如果在函数开头 `call` 原厂初始化、之后再 `return`，`r0` 已被我们的代码覆盖，
原厂启动拿到错误返回值 → 起不来。

**正确做法**：把原厂初始化调用作为函数的**最后一条语句**（编译器生成尾跳转）：

```asm
438003a: r0 = 0x401A152
4380040: {rets, r4} = [sp++]     ← 恢复栈帧，rets 指回 crt0
4380042: goto r0                 ← 尾跳转，原厂的返回值直接给 crt0
```

---

## 三、固件格式（全部已验证）

```
0x000000  flash 头 32B           ENC 0xFFFF   PID="AC791N_STORY"
0x000020  顶层文件表             ENC 0xFFFF
0x0000C0  uboot.boot_debug       21,476 B（头部 ENC FFFF 可解，负载不透明）
0x0054A4  isd_config.ini         二进制键值流
0x006000  BANK1  dir head ENC FFFF / table SFC / payload @0x6140, len 0x4d14d0
0x7F5000  BANK2  dir head ENC FFFF / table SFC / payload @0x7F5140, len 0x4d7af8
0xFE4000  VM 0x8000 / BTIF 0xFEC000 / PROFILE 0xFED000
0xFEF000  key_mac（设备身份，勿动）
```

- **bank 选择**：`dir head [6:8]` 为 tag，bank1=`0x003D`、bank2=`0x003E`，
  启动 tag 较大的 **bank2**
- **ENC**：`b ^= key&0xFF`，`key = (key<<1) ^ (key&0x8000 ? 0x1021 : 0)`
- **SFC**：每 32 字节一块，`key = chipkey ^ (rel>>2)`，块内 LFSR 推进
- **CRC16**：0x1021 / init 0（XMODEM）

### 已验证的字段公式

| 字段 | 公式 |
| --- | --- |
| 所有头 CRC `[0:2]` | `crc16(entry[2:32])` |
| `app.lz4` dcrc `[2:4]` | `crc16(明文 LZ4 流)` |
| `app_area_head` dcrc `[2:4]` | `crc16(明文区 rel 0x20 .. cfg_tool 末)` |
| `dir head [2:4]` / `[4:6]` | **不需要正确**（实验证明重打包时留旧值也能启动） |

### 不需要做的事

- 不需要重算 `dir head [2:4]/[4:6]`（两个 bank 自检对不上任何标准算法，但实测不影响启动）
- 不需要用原厂的 LZ4 打包器（`lz4.block.compress` 生成的流引导可解）

---

## 四、构建与烧录

```powershell
# 构建（500 页）
python D:\NewProject\build_inject_bank2.py `
  D:\NewProject\comic-test\out_yishou_full\frames.bin 500 inject_500.bin

# 烧录（设备需在原厂模式，USB 出现）
python jlwin\run_jl.py --device jl:WL82 "write 0 backup\inject_500.bin" "reset"

# 验证进度确实写进去了：翻几页后读回前 0x40 字节
python jlwin\run_jl.py --device jl:WL82 "dump 0xCCD000 0x40"
```

源码：`D:\NewProject\jieli-ac79\inject\src\reader_main.c`（界面与保存策略）、
`flash_wr.c`（SPI-NOR 编程）、`epd_ssd1680.c`、`hal_ram.c`
链接脚本：`D:\NewProject\jieli-ac79\inject\reader.ld`（`. = 0x4380000`）
构建脚本会把 `PROGRESS_ADDR / PROGRESS_SLOTS / SAVE_STEP` 写进 `pages.h`。

---

## 五、救砖（实战 10 次，100% 成功）

```
1. 拆后壳（卡扣，无螺丝）
2. 找 SPI NOR：GigaDevice MD25Q128，SOP8，pin1 在左下角
3. 拔电池插头
4. 镊子压住 flash 左侧 pin2(DO) + pin4(GND)，保持短接
5. 保持压着，插回电池
6. 保持 2 秒，松开
7. 枚举 "WL82 UBOOT1.00" 后：
   python jlwin\run_jl.py --device jl:WL82 "write 0 backup\ace1s_spiflash_16M.bin" "reset"
```

---

## 六、阅读进度记忆（已实现）

开机读回上次的页号，直接停在那里。

| 时机 | 是否写 flash |
| --- | --- |
| 单页翻动 | 距上次保存 ≥4 页时写一次 |
| 长按跳 40 页 | 松手时写一次 |
| 按小圆键交还原厂 | 写一次（精确到当前页） |
| 大圆键全刷 | 不写（页号没变） |

掉电最坏丢 3 页；按小圆键退出永久不丢。

**存储**：`0xCCD000` 起 4 个 4KB 扇区当环形。bank2 槽位结束于 `0xCCCAF8`，
VM 区从 `0xFE4000` 开始，这中间的 3.2MB 在出厂镜像里全是 `FF`，两个 bank 的
目录和 CRC 都不覆盖它（构建脚本每次都会重新确认这段是空白）。

记录 20 字节：`magic / seq / page / ~page / crc16 / pad`。

- 写入永远落到"下一个"扇区，**从不覆盖当前有效记录** → 保存过程中断电只会丢最新一条，上一条仍在；
- 4 个扇区轮转分摊擦写，按每 4 页一次算，单扇区 10 万次寿命 ≈ 全盘 160 万页；
- 读回时校验 magic、`~page`、crc16 和页号范围，任何一条不过就当没有记录，回到第 1 页；
- 首次保存若校验不过，会先尝试清一次状态寄存器保护位再重试；仍失败则本次开机不再写 flash，
  阅读器照常工作（只丢记忆功能）。

源码：`D:\NewProject\jieli-ac79\inject\src\flash_wr.c`（驱动）＋ `reader_main.c`（保存策略）。

**真机验证（2026-12-06）**：翻到第 10 页 → 针孔重启 → 开屏停在第 10 页，擦除/编程/读回
整条链路生效。烧录后回读 `0x7F5000` 与镜像逐字节一致，`0xCCD000` 起始为空白。

---

## 七、flash 写入是怎么打通的（推翻旧结论）

第七节原先的结论是"直接操作 SFC 控制器不可行，因为 `struct sfc_regs` 没有数据寄存器"。
这个判断只对了一半：**SFC 确实不用来发字节，走的是 SPI0**，而 SPI0 有现成的数据口。

关键是 SDK 的驱动是**以 LLVM bitcode 形式发的**（`cpu/wl82/liba/cpu.a` 里 `vm_sfc.c.o`
头是 `42 43 C0 DE`），所以可以直接 `opt -S` 出 IR 看寄存器访问，不需要反汇编，也不需要
在 1.7MB 剥离符号里找函数地址：

```powershell
llvm-ar x cpu.a vm_sfc.c.o
opt -S vm_sfc.c.o -o vm_sfc.ll
```

从 IR 里拿到的真实寄存器映射（与 `WL82.h` 的 `JL_SFC` / `JL_SPI0` 定义互相印证）：

| 用途 | 地址 | 说明 |
| --- | --- | --- |
| SFC CON | `0x40200` | bit31 = 忙；置 0 停控制器，用完恢复 |
| SFC CODE | `0x40208` | DMA 数据口，字节方式用不到 |
| SPI0 CON | `0x11C00` | bit3 启动、bit12 读方向、bit15 完成、bit14 应答 |
| SPI0 BUF | `0x11C08` | **命令/地址/数据都从这里进出** |
| 端口 D OUT | `0x500C0` | bit0 = flash /CS（1 = 释放） |
| 端口 D DIR | `0x500C8` | bit0 = 0 → 输出 |
| Pad 控制 | `0x5101C` | bit5 拉低时 SPI0 接管 flash 引脚 |

`enter_spi_code` 的完整动作（照抄驱动）：

```
等 0x40200 bit31 落 → 存下 0x40200 和 0x11C00
0x40200 = 0          停 SFC
0x5101C &= ~0x20
0x11C00 = 0 → 0x11C00 = 0x1029     字节方式（SDK 对未知 flash 的默认值）
```

退出时反向恢复。因为阅读器代码在 SDRAM `0x4380000`、帧数据也在 SDRAM，停 SFC
不影响取指。

一次擦写的完整序列：

```
enter_spi_code
  → 若 SFC 旧的读模式位 (con>>8)&0xF 是 6 或 7，先送 1/2 个 0xFF 退出连续读模式
  → WREN 0x06
  → 擦：0x20 + 24 位地址     写：0x02 + 地址 + 数据
  → 读状态 0x05 轮询到 bit0 = 0
  → 把连续读模式重新武装回去（见下）
exit_spi_code
```

**不能漏的最后一步**：原厂 `__norflash_read` 里有一张按 con bits 8–11 选读命令的表，模式 6 用
`0xBB`、模式 7 用 `0xEB`，两者都带模式字节 `0xA0`，意思是"保持连续读"。所以每个 flash 事务在
`exit_continue_mode()` 送完 `0xFF` 之后，都必须再调 `enter_continue_mode()` 把连续读重新武装：
模式 6 发 `0xBB` + `00 00 00 A0` 再读 1 字节，模式 7 发 `0xEB` + 同样 4 字节再读 2 个 dummy，
线宽按 con 切到 2 线（`(con & ~0x0B09) | 0x400`）或 4 线（`(con & ~0x0609) | 0x900`）。
少这一步，SFC 后续的映射读会拿到错数据。

之所以之前"三条路都不通"，还因为第 1、2 条本身就不是必须的：

| 旧结论 | 实际情况 |
| --- | --- |
| `norflash_write` 要 `struct device *` | 不需要，直接用 SPI0 寄存器 |
| 库函数地址在剥离符号里找不到 | 不需要找，寄存器够简单 |
| SFC 无数据寄存器 | 数据口在 SPI0 `0x11C08` |
| P33 寄存器全被占 | 用不上了，flash 能写 |

---

## 八、已知现象：背单词界面有方框（不是故障）

原厂字库不覆盖全部汉字，背单词界面里部分生僻字显示成空心方框，同一屏里其余文字正常。
**与注入固件无关**，判定方法（已实际验证过）：

> 断电后**按住小圆键开机** —— `reader_entry` 在 boot gate 里看到按键就直接尾调用原厂 init，
> `flash_read_id` 和 4 个进度扇区的读取一行都不会执行。此时方框数量与「进过阅读器之后再切回来」
> 完全一致。

所以这条不要往 flash 读损坏的方向查。小说页面是预渲染的 1-bit 位图，不受原厂字库影响。

**补充（2026-12-07）**：实际情况比"覆盖不全"更糟——这台设备上的老 app **只有一两个字能显示**，
其余全是方框，说明它根本没加载到字库（编译进去的只有零星几个字形）。
OTA 更新带来的 `font_16.bin` 等资源对它无效（版本不匹配，见第十节第 4 条）。
即"设备可以显示中文"这件事，只有新固件做得到。

---

## 九、按键与接线速查

```
墨水屏 SSD1680：SCK PC09, MOSI PC10, CS PC06, DC PC07, RST PC08, BUSY PC05(高=忙)
按键（低有效）：上 PC01, 下 PA07, 左 PH03, 右 PC00, 大圆 PA08, 小圆 PA10
GPIO 端口 A–H：0x50000 + 0x40×端口号；OUT 0x00, IN 0x04, DIR 0x08(1=输入)
SFC flash 控制器：0x40200 (CON/BAUD/CODE 0x40208/BASE_ADR)
SPI0（字节方式访问 flash）：CON 0x11C00, BUF 0x11C08
flash /CS：PD00 → 端口D OUT 0x500C0 / DIR 0x500C8；pad 开关 0x5101C bit5
P33 串行总线：CON 0x13e08, BUF 0x13e0c
软复位：*(u32*)0x10000 |= 1<<4
```

---

## 十、2026-12-07 夜：原厂 OTA、双 bank 与资源区

### 现在的设备状态（可用）

| 项 | 状态 |
| --- | --- |
| 镜像 | `backup\fallback_final.bin` |
| 默认启动 | 阅读器（bank2，tag `0x40`），500 页 + 进度记忆 |
| 按小圆键 | 尾调用进 bank2 自带的老 app（能进，中文是方框） |
| 针孔重启 | 回到阅读器，停在原来那页 |
| bank1 | 老 app 的槽位，载荷已被资源区覆盖（失效，但永远不启动它） |

**设备从没被写坏过**：所有失败尝试都只影响 bank1 的头部，bank2 的阅读器一直是好的，最坏情况是退回阅读器。

### 这一夜推翻/确立的事实

**1. 原厂 OTA 把资源区带回来了** —— `update.ufw` 刷入后，bank1 从 4.84MB 涨到 7.2MB（tag `0x3D`→`0x3F`），
app 载荷后面多了 5.65MB 的 sdfile 资源区（`0x149C45..0x6EF4EB`）。里面有：

```
font_16.bin 3,062,344   font_12.bin 1,279,556   bold_24.bin 298,444
fr_sp_16 / japan_16 / korea_16 / label_16 / mark_16
ABCmusic.mp3 / chop.mp3 / error.mp3     h_*.png t_*.png（图标）
```

**2. sdfile 目录项格式（32 字节）**

```
marker(4, 形如 82 FF 00 00) + 名字(16, NUL 结尾补 FF) + crc(4) + size(4) + offset(4)
```

两个 app 里都各含一次 `EXT_RESERVED`、各含 `font_16.bin` 路径 —— 定位器是同一套，靠扫描找。

**3. 资源区是按位置扰码的** —— 把整段数据搬走后必须按新地址重新用 `sfc()` 扰码，
否则读出来是乱的。这一点在把 bank1 尾部整体后移 10,466 字节时踩过。

**4. 老 app 与新字库不兼容（死路）** —— 把新固件的资源区原样搬到老固件的同一批地址上
（地址相同、扰码相位相同），老 app 仍然只有一两个字能显示。两份固件的
header / 顶层表 / isd_config / uboot **完全相同**，所以不是缺分区声明，而是
字库版本与 app 不匹配。**"老 app + 新资源"这条路不要再试。**

**5. 运行期改写 `0x6000` 目录头不可靠，禁止再做** —— 想让 bank1 的 tag 超过 bank2（`0x3F`→`0x41`）
必须擦除整个 4KB 扇区（tag 需要把 0 位变 1 位）。实测：
- 擦除被状态寄存器保护位挡住，而且**擦除失败不报错**；
- 加 `0x50` EWSR 解锁后仍会中途失败，失败后扇区被擦空 → bank1 头丢失；
- 每次尝试都是破坏性的，且失败后尾调用会卡在读取毁掉的目录上。

所以"改 tag 实现双 bank 切换"的方案**放弃**。要切换 bank，只能在**刷机时**决定 tag。

**6. 帧数据不能走 SPI 分页读** —— 把 2.9MB 帧放 flash、每翻页用 SPI 读 5808 字节，
画面正常，但会把 SFC/原厂驱动需要的状态搅坏：原厂 app 的读（切换）和我们的擦写（保存）
同时失效。原因是我们没补厂商在事务前后调的
`cpu_enter_sfc_critical` / `sfc_drop_cache` / `icache_flush`。

**7. SFC 映射窗口在 crt0 时不可用** —— `flash_addr2cpu_addr()` 用的是运行时配置的
`{flash_addr_begin, cpu_addr_begin}` 映射对（`flash_info[7]`），注入点上还没建立。
直接读 `0x2000000 + offset` 得到全黑乱码。

**8. 老 crt0 的清零窗口会随 app 变大** —— 老固件清 `0x41954E0..0x437651C`，
新固件清 `0x41AA7C0..0x438C7C0`。注入点必须每次从 crt0 反汇编里**重新读**，
不能沿用常量（`reader.ld` 里的 `. = 0x4390000` 就是为此改的）。

### 若继续做（下一轮的唯一推荐路径）

把阅读器注入**新 app**（bank1），帧数据**只在开机时一次性读进 SDRAM**，之后整个会话不再碰 flash：

1. 开机一次读 2.9MB（约 6–15 秒），放进 `0x4390000` 以上的 SDRAM；
2. 之后翻页只从 SDRAM 取，不再有任何 SPI 事务；
3. 退出时尾调用新 app 的 init（`0x401A426`），中文应该正常；
4. 资源区整体后移约 10KB —— 已验证 bootloader 能接受这个位移（阅读器画面正常过）。

风险：如果开机那次批量读仍把 SFC 状态搞坏，原厂 app 之后还是读不到资源。
那时才需要去 app 里定位 `sfc_drop_cache`，在读完时补调一次。

### 工具与踩坑（这一夜学到的操作细节）

```powershell
# 设备不再以 jl: 名字解析，用物理盘号直连
python jlwin\run_jl.py --device \\.\PhysicalDrive1 "write 0 <image>" "reset"

# 16MB 整片 write 会随机中途失败（WinError 31 / 121），必须分块
#   tmp\flash_chunks.py <image>   1MB 擦+写，每块重试 3 次
#   tmp\repair_flash.py <image>   逐 256KB 回读比对，不一致的块重写并验证

# 读整片同理：tmp\dump_fill.py（1MB → 256K → 64K 降级重试）
```

- `reset` 报 `Transfer failed: [WinError 121]` 是**正常的**：设备已离开 USB 去启动固件。
- 枚举成 `WL82 UDISK` = 原生下载模式但工具打不开；要 `WL82 UBOOT1.00` 才是可烧写状态。
- 写完必须**逐块回读校验**：chunk 0（flash 头 + 目录头）失败过一次，导致整片头部被擦空。

### 手上的镜像

| 文件 | 说明 |
| --- | --- |
| `backup\ace1s_spiflash_16M.bin` | 出厂原始（无资源） |
| `backup\ace1s_after_update_16M.bin` | OTA 更新后（含资源），sha256 `7103e9f7…` |
| `backup\fallback_final.bin` | **当前设备**：老 app + 阅读器 + 搬来的资源区 |
| `backup\inject_combo.bin` | 双 bank 切换版（tag `0x40`/`0x41`），切换不可靠，留作对照 |
| `backup\inject_bank1.bin` | 新 app + 阅读器 + 位移资源（帧走映射，全黑），作废 |
| `backup\inject_500.bin` | 最早的 bank2 阅读器（帧内嵌），可用 |

---

## 十一、2026-12-07 白天：bank1 注入成功 —— 两个根因

设备现在跑的是 **新 app（含资源、中文正常）+ 500 页阅读器 + 进度记忆**，
按小圆键尾调用进原厂背单词。成功的镜像：`backup\reader_bank1_bss.bin`。

这一轮失败了很多次，最后是**两个独立缺陷**叠加造成的，两个都必须修：

### 根因 A：`app_area_head.len` 的语义不是"压缩流长度"

```
OTA 原件:  app_area_head.len = 0x143C45
           app.lz4.len       = 0x1439A6        ← 两者不相等
           cfg_addr + cfg_len = 0x143AC6 + 0x17F = 0x143C45   ← 与 ah.len 完全相等
           TABLE(0x6020) + ah.len = 0x149C65 = 资源区起始
```

**`app_area_head.len` 是"资源区相对偏移"（= cfg_tool 的结尾），
bootloader / app 用它算 sdfile 入口。**

我此前把它写成了压缩流长度（bank1 两次注入分别偏 `0x1F1F`、`0x29F`），
结果是：**资源内容一个字节都没坏，但程序永远找不到它** —— 表现为
"英文正常、中文全方框"。这也解释了那次"切换和保存都没了"：原厂 app
初始化时找不到资源区就卡住了。

判定实验很有力：只把这一个字段（连同随之重算的 dcrc）改对，最小 20 字节交接桩
就让中文恢复正常。

### 根因 B：注入程序没有清零 `.bss`

```c
static unsigned stable;      static uint8_t queue[16];
static unsigned q_head, q_tail;   static uint8_t same_count[8];
```

这些按键状态/事件队列变量都在 `.bss`，而：

- `reader.ld` 里 `.bss (NOLOAD)` 不写进镜像；
- crt0 只清 `0x41AA7C0..0x438C7C0`（原厂自己的 BSS 窗口）；
- 我们的 `.bss`（`0x4390E50..0x4393560`）在两个范围之外 → **初值是 SDRAM 残留**。

后果：`hal_key_event()` 面对的不是空队列，杂散事件反复命中
`if (ev & (HK_OK | HK_POWER)) { show(0); }` —— 而这条分支正是
**"页码不变也整屏刷新"**，于是表现为"同一页、约每秒一次整屏闪烁"。

修法（`reader_entry()` 第一句，早于 `hal_init()`）：

```c
extern uint32_t __bss_start[], __bss_end[];
for (volatile uint32_t *p = __bss_start; p < __bss_end; ++p) *p = 0;
```

顺带发现：`save_enabled` 被编译器放进了 `.bss`（不在 `.data`），
它"初值 1"从来没生效过，之前靠垃圾值碰巧非零。清零后必须显式
`save_enabled = 1;`，否则进度保存会静默失效。

### bank1 的关键地址（换固件必须重取）

| 项 | 值 | 来源 |
| --- | --- | --- |
| crt0 调用点 | `0x040001AA` → `0x0401A426` | 反汇编 crt0 |
| crt0 `sp` | `0x01C14468` | `4000124: sp = 29443176` |
| crt0 返回地址 | `0x040001B0` | 调用点 + 6 |
| crt0 清零窗口 | `0x41AA7C0 .. 0x438C7C0` | `4000188/400190` 的常量 |
| 阅读器代码槽 | `0x04390000` | 必须高于清零窗口 |
| 帧数据（flash） | `0x007F6000` + 500×5808 | 落在 bank2 载荷区，不与 bank1 槽位冲突 |
| 进度扇区 | `0x00CCD000` 起 4×4KB | bank2 槽位之后、VM 之前 |

交接方式：**尾跳**。原厂 init 通过 `[--sp] = {rets, r4}` 保存返回地址、
`{pc,r4} = [sp++]` 弹回，所以只要它执行 `call` 时 `sp`/`rets` 与 crt0 一致，
它自己就会返回 crt0，`r0` 原样成为 main 的实参。**不需要任何跨调用的寄存器保存**
（`r2` 会被原厂 init 覆盖，不能用来暂存 rets）。

### 另外两个分析上的坑（只影响分析脚本，不影响构建）

1. **扰码按 32 字节块播种**：`key = CHIPKEY ^ block_index`，块内 LFSR 推进。
   起点不在块边界时必须先推进 `rel & 31` 步。漏掉这一步会让**任何非对齐起点
   的前 32 字节解错**——我曾据此误判"资源区被搬坏"，实际数据完全正确
   （整段 5.89MB 逐字节相同）。
2. **判断"注入是否破坏原厂数据"要比对整段**，不要只比资源区。有效做法：
   块级 diff + 逐字段 CRC 独立复算（用 OTA 原件自己的 dcrc 值验证算法，
   而不是拿新镜像自洽）。

### 烧录（这一轮的稳定流程）

```powershell
# 设备用物理盘号直连（jl: 名字已解析不到）
python jlwin\run_jl.py --device \.\PhysicalDrive1 "write 0 <image>" "reset"

# 16MB 整片写会随机中途失败，必须分块 + 逐块回读校验
python tmp\flash_chunks.py <image>      # 1MB 擦+写，每块重试 3 次
python tmp\repair_flash.py <image>      # 逐 256KB 回读比对，不一致的重写并验证
```

`chunk 0`（flash 头 + bank1 目录头）失败过一次，被修复逻辑重写 4 个块后校验通过；
**写完必须校验，否则头部被擦空会导致设备直接停在下载模式**。

---

## 十二、2026-12-07 傍晚：升级为实时文本阅读器（M3 完成）

设备现在跑 `backup\m3_reader_text.bin`：**不再预渲染图片**，而是从 flash 装载字库+书籍
到 SDRAM，实时排版渲染 264×176，1082 页，按键翻页 / 长按跳页 / 全刷清残影 / 进度保存 /
小圆回原厂。翻页只读 SDRAM，不碰 flash。回退基线 `reader_bank1_bss.bin` 原样未动。

### 三层架构（互不耦合，别破坏）

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 装载 | `m3/book_loader.c` | flash→SDRAM 一次性装载 + CRC/回读校验 |
| 排版 | `m2/text_engine.c` | **唯一**排版实现，`te_next_line` 单点断行，`TE_STATIC_STATE` |
| 视图 | `m3/text_view.c` | 页表（固定 `0x43C0000`）+ 页码↔字节偏移 + `tv_render` |
| 入口 | `m3/reader_text.c` | 按键循环 + 进度 + 交接（嫁接 `reader_main.c`） |

**分页与渲染必须共用 `te_next_line`**，绝不能再写两套逐字符循环——之前两套逻辑缩进
状态不同步，同一段文本分页差一个字，就是这个教训。

### 内存布局（8MB SDRAM）

```
0x04390000..   阅读器代码 + .data + .bss（末尾 0x4396xxx，余量充足）
0x043C0000     页表（256KiB 预留，1082 页只用 4.3KB）
0x04400000     字库 font16.bin（284,451 B，7687 字形，CRC 7394ABB9）
0x04480000     书籍文本（435,400 B）
flash: 字库 0x6F8000 / 文本 0x740000（原样存）/ 进度 0xCCD000
```

### 这一阶段修掉的 4 个 bug（每个都加了防护）

**Bug 1 入口没被调用，原厂正常跑。** `reader.ld` 把 `KEEP(*(.text.entry))` 放在
`0x4390000` 最前，入口函数**必须**带 `__attribute__((section(".text.entry")))` 才落在那。
测试入口漏了，`0x4390000` 变成 `put32` 助手，crt0 调它写 4 字节就返回，原厂照常启动。
**防护：构建硬断言——链接后 `reader_entry` 不在 `0x4390000` 即 FATAL。**

**Bug 2 装载 2 秒失败、整屏全黑。** 字库/文本用 `sfc()` 扰码存，但设备用 `flash_read`
（裸 SPI `0x03`）读，**不解扰码** → 读出乱码 → CRC 不符。帧数据原样存所以一直正常。
**修复：字库/文本改原样存。防护：校验脚本按"原样"比对（模拟裸 SPI 读到的字节）。**

**Bug 3 每个字左右两半互换。** 字库生成用 `struct.pack('<H', row)`（小端）把右半放 byte0，
而 blit/帧/面板都按 MSB-first（byte0=左半）读。**修复：改 `'>H'`。教训：字形行序、帧缓冲、
面板三方字节序必须一致。**

**Bug 4 烧录随机崩在 `w_XX.bin` 丢失。** 多次挂起的烧录任务竞争同一批 `w_*.bin`，新任务
启动前的 `Remove-Item` 把还在跑的旧任务的文件删了。**修复：`flash_chunks`/`repair_flash`
改用进程号独立临时目录 + 写前即时重建。**

### 操作经验

- **墨水屏断电保留画面**——"看到原厂"可能是残留画面，先按按键确认是否真在跑。
- **诊断要分阶段落记录**（每阶段独立扇区偏移），失败也能定位停在哪一步。
- **测试固件失败时回落原厂**（起 USB），工具就能从 UDISK 自动发 `FC 0A` 进下载模式，免短接。
- 工具从 UDISK 自动进下载模式是 `run_jl` 内置行为；裸机循环不起 USB 时才必须短接。

### 下一步 M4（可选）

书签 / 目录跳转 / 页码定位（都基于字节偏移页表）、长按步长可调、闲置休眠 + 动态降频。
