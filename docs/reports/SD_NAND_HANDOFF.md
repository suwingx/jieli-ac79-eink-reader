# SD NAND（4 GB）路线 —— 交接文档

给下一个会话说清楚：目标、已知事实、已经打通的、卡在哪、怎么往下走。

## 2026-12-07 更新（先读这段）

第一步的「在 SDK 里编最小 app」已经做完，细节见 **`m4/SD_TEST_APP.md`**。要点的：

- **`struct sdmmc_platform_data` 的真值从原厂镜像里挖出来了**（`m4/find_sd_pdata.py`，全镜像唯一命中）：
  `port 'A'`、`irq 17`、`data_width 4`、`detect SD_CMD_DECT`、**speed 40 MHz**、`sfr 0x11400`，
  连 `port_init = 0x408E526`、`power = 0x4093392` 两个固件函数入口一起拿到。
  也就是说下面「平台数据结构」那节里靠猜的部分，现在不用猜了。
- 最小 app 在 `apps/demo/sd_test/`，能编、能链接，`app.bin` 283 KB；
  `board.c` 的 `device_table` 里加了 `{"sd0", &sd_dev_ops, &sd0_data}` ——
  这是之前 `mount` 挂不上的直接原因（`dev_online("sd0")` 找不到设备节点）。
- 烧录镜像 `m4/build_sdtest_image.py` 只替换原厂 app 槽的 `app.lz4` 载荷
  （改一个 size 字段 + 它的 CRC），其余 16 MB 与原厂备份逐页相同，脚本自带反解自校验。
- 还没碰真机。动设备前先读 `m4/SD_TEST_APP.md` 第 3 节（烧什么 / 怎么退）。

## 目标

让注入式阅读器直接从板载 **4 GB SD NAND** 读文件（书、字库、甚至多本书），摆脱 16 MB SPI flash 的容量限制。

## 硬件与固件事实（已验证）

| 项 | 值 |
| --- | --- |
| SoC | 杰理 AC7916AB（内部代号 WL82 / AC791N），320 MHz，pi32v2 内核 |
| SDRAM | 8 MB（`0x4000000..0x4800000`） |
| SPI NOR | 16 MB（GigaDevice，JEDEC `0xC84018`），chipkey `0xF181` |
| **SD NAND** | **4 GB，FAT 文件系统，原厂用它放词书**（无 TF 卡槽，是贴片） |
| 屏幕 | SSD1680，264×176，装反了要用方向参数 3 |
| 原厂版本 | AC7916AB_1V5.8.1 |

固件里的证据（`tmp/app_strings.txt` 是全部字符串）：

```
storage/sd0/C/book/      ← 原厂从 SD 卡读书的路径
storage/sd0/C/update.ufw ← 从 SD 卡升级
storage/sd1/C/
mount %s fail / mount %s suss / unmount %s
sdfile  mnt/sdfile  mnt/sdfile/res/
f_read  f_write  fs_open  fs_dir_open  fs_dir_read  fs_dir_close
lv_fs_open  lv_fs_read_cached  lv_fs_drv_register
%[ ... ] sd space:%d kb
```

## 已经打通的（这是关键成果，别重做）

### 1. 杰理 LTO bitcode 库 → 可链接的原生对象

杰理把驱动和文件系统以 **LLVM bitcode** 形式发布（`*.a` 里是 bitcode 不是 ELF）：

- GNU ld 直接读 → `File format not recognized`
- `pi32v2-ld -plugin LLVMgold.dll` → `Could not open file: permission denied`（插件加载失败）
- **可行解**：`clang -target pi32v2 -mcpu=r3 -Oz -c -x ir member.bc -o member.o`

工具：`m4/convert_libs.py`（配套 `m4/ar_extract.py`）

```
fs          23 成员  23 ok
cpu         80 成员  80 ok
system      46 成员  46 ok
common_lib  21 成员  21 ok
合计 170 个，零失败 → m4/libwork/*_native.a
```

**坑**：`fs.a` 里 `fat_compact.c.o` 出现两次，名字相同内容不同。用 `llvm-ar x` 会互相覆盖、丢符号。必须按序号提取（`m4/ar_extract.py` 自己解析 ar 格式），否则会缺 `__fat_fscan_subpath_or_pre_dir`。

### 2. 文件 API 已能链接进注入镜像

`m4/sd_probe.c` 验证过 `mount` / `fopen` / `fread` / `fclose` 都能编进来。

`fs.a` 导出的 API 是**标准 C 名字**，不是 `f_read`：

```
fopen  fopen_by_utf8  fopen_dir_info  fread  fread_fast  fwrite
fseek  fseek_fast  fclose  mount  unmount  fmount_exist  fmount_get
f_opendir  f_readnextdir  f_Getname  f_Getpath  f_Rename  f_format
```

### 3. 链接期的机械补齐

`m4/autofix.py` 会反复链接、抓未定义符号、自动分类补齐：

- `*_begin` / `*_end` → 链接脚本里包一个空段
- `log_tag_const_*` → `const char = 0`
- 全大写常量 → `const int = 0`（之后按 `lib_system_config.c` 填真值）

已经手工补过并确定的（在 `m4/sdk_compat.c`）：

```c
sys_local_irq_disable/enable、__local_irq_disable、local_irq_*
cpu_in_irq、cpu_irq_disabled、__local_irq_lock_cnt
os_enter_critical/os_exit_critical、jiffies、wf_set_phcom_cnt
syscfg_read/write(_sec)、vm_malloc/vm_free、config_asser、cpu_assert_debug
strcmp/strncmp/strcpy/strcat/strncat/strncpy/strstr/strrchr/strchr/memmove
log_tag_const_{v,d,i,w,e}_JLFS 等
FATFS_RW_MAX_CACHE=32768、VIRFAT_FLASH_ENABLE=0、FATFS_TIMESORT_NUM=128 等
```

链接脚本要收的段（`m4/sd.ld` 由 autofix 生成）：

```
.vfs_operations   (vfs_ops_begin/end)   ← 文件系统靠这个段自注册
.device_node      (device_node_begin/end) ← 设备靠这个段自注册
lp_target、clock_critical_handler 等
```

## 卡在哪

继续链接会一个接一个牵出驱动本体：

```
syscfg_read/write → usb_control_msg → norflash_write_cpu_unhold
→ norflash_write_readback_check_en → _SPI_CODE_START/END → ...
```

要让 `mount("storage/sd0")` 真正跑起来，缺的是：

1. **设备框架**：`dev_open` / `device_node` 里要有 sd0 设备条目，否则 `mount` 找不到设备
2. **SD 主控驱动**：`sdmmc_0_port_init` 在 `cpu_native.a` 里有，但它需要 `struct sdmmc_platform_data`（见下）
3. **基础设施**：IRQ、时钟、`jiffies` 计时、可能的任务调度 —— 注入环境里这些都没跑起来

**最要命的一条**：把 `cpu.a` 链进镜像会带进**第二份 SFC/norflash 驱动**，和固件里正在跑的那份抢同一套寄存器（字库和文本都靠那份读 flash）。

## 建议的做法（按顺序）

### 第一步：先在 SDK 里验证，别在注入环境试

结论要在**能跑 OS 的 SDK 工程**里拿到，而不是裸机注入环境：

1. 用 `fw-AC79_AIoT_SDK` 建一个最小 app（`apps/demo/` 里挑最像的做模板）
2. 调 `sdmmc_0_port_init` + `mount("storage/sd0", "sd0", 0)` + `fopen/fread` 读一个文件
3. 跑通 → 拿到**完整的调用序列、platform_data 实参、时序要求**

平台数据结构（`include_lib/driver/cpu/wl82/asm/sdmmc.h`）：

```c
struct sdmmc_platform_data {
    char port; u8 irq; u8 data_width; u8 priority;
    u8 detect_mode; u8 detect_io; u8 detect_io_level; u8 detect_time_interval;
    u16 detect_timeout; u8 hd_enable; u32 speed;
    volatile u32 *sfr;                       /* = &JL_SD0->CON0 */
    int  (*detect_func)(const struct sdmmc_platform_data *);
    void (*port_init)(const struct sdmmc_platform_data *, int mode);
    void (*power)(u8 on);
};
/* SD0 用的是：.irq = IRQ_SD0_IDX, .sfr = &JL_SD0->CON0,
   .port_init = sdmmc_0_port_init, detect_time_interval 250, detect_timeout 1000 */

/* 寄存器基址 */
lsfr_base = 0x10000
map_adr(grp, adr) = (64*grp + adr) * 4
JL_SD0_BASE = 0x10000 + map_adr(0x14, 0) = 0x11400
JL_SD1_BASE = 0x10000 + map_adr(0x15, 0) = 0x11500
```

### 第二步：决定接入方式

拿到能跑的序列后，三选一：

| 方式 | 说明 | 风险 |
| --- | --- | --- |
| A. 移植 SDK 驱动到注入环境 | 把 SD 驱动 + FAT 编进阅读器，自己补 IRQ/时钟 | 会和固件的 SFC 驱动抢寄存器 |
| B. 调固件里已有的驱动 | 反出原厂 `mount`/`fopen` 地址直接调 | 需要摸清 ABI 和它依赖的全局态（BSS 由 crt0 清零，驱动可能靠惰性初始化） |
| C. 自己实现 SD + FAT | SD SPI/SDIO 模式 + FAT32 读，约 1–2 千行 | 要先确定 SD0 接在哪些引脚，可能和按键脚冲突 |

**B 的现状**：文件系统模块已定位在 `0x4088E00` 附近（`f_write` 的 assert 引用点），但 `fs_open`/`f_read`/`mount %s fail` 这些字符串**没有绝对引用**——它们靠基址+偏移访问，直接 xref 搜不到。`find_sd.py` / `find_funcs.py` / `find_mount.py` 就是干这个的，目前只到"定位字符串和模块"，没到"拿到函数入口"。

### 第三步：读写路径

书怎么进 SD：

- 原厂 USB 是否把 SD 暴露成 U 盘？（插 USB 看 Windows 有没有 4 GB 盘符）——有的话用户直接从电脑拷 txt
- 没有的话，只能由设备自己写（需要 FAT 写），或做成原厂那种升级包流程
- 也可以绕开 FAT：把书写在卡尾的裸扇区，按块读（这样只需要 SD 块读写，不需要 FAT）

## 交付物清单（都在 `D:\NewProject`）

| 路径 | 用途 |
| --- | --- |
| `m4/convert_libs.py` | 批量 bitcode → 原生对象，重建 4 个 `_native.a` |
| `m4/ar_extract.py` | 按序号提取 ar 成员（处理重名） |
| `m4/autofix.py` | 迭代链接、自动补段符号/日志标签/常量 |
| `m4/sdk_compat.c` | 手工补齐的 OS/assert/字符串/配置常量 |
| `m4/sd_probe.c` | mount + fopen + fread 的链接探针 |
| `m4/link_probe.bat` | 探针链接脚本（无 autofix 时用） |
| `m4/dump_app.py` | 把 bank1 app 反汇编成 `tmp/app_b1_dis.txt`（67 万行） |
| `m4/dump_strings.py` | 导出 `tmp/app_strings.txt` |
| `m4/find_sd.py` `find_funcs.py` `find_mount.py` `find_fsdrv.py` | 字符串 xref / 函数入口定位 |
| `m4/libwork/*_native.a` | 转换好的四个原生库（fs/cpu/system/common_lib） |
| `tmp/app_b1.bin` `tmp/app_b1_dis.txt` `tmp/app_strings.txt` | 反汇编与字符串 |
| `fw-AC79_AIoT_SDK/` | 杰理 SDK 源码与头文件 |

关键 SDK 头：

```
include_lib/driver/cpu/wl82/asm/sdmmc.h      platform_data + 端口初始化
include_lib/driver/cpu/wl82/asm/WL82.h       寄存器基址、JL_SD_TypeDef
include_lib/driver/device/sdio/*.h           sd.h / mmc.h / card.h / sdio_host.h
include_lib/driver/device/device.h           device/device_node 框架
apps/common/config/log_config/lib_system_config.c   全部 config 常量真值
```

工具链：`D:\NewProject\jieli-ac79\jl-tc\pi32\bin`（clang 4.0.1 fork，`-target pi32v2 -mcpu=r3`）

## 雷区

- **不要动** `backup/reader_bank1_bss.bin`（稳定回退基线）
- **不要动** bank1 的资源包（动了原厂 app 会卡在初始化，不是变方框）
- 烧录：`tmp/flash_chunks.py`（1 MB 擦写，3 次重试）+ `tmp/repair_flash.py`（256 KB 回读比对）
- 短接进下载模式才可靠；`reset` 命令经常不生效，要拔电池
- 注入程序的 `.bss` 必须自己清（crt0 只清它自己的窗口）
- 目标设备上跑着阅读器（`m4_reader_vol.bin`），改动前先备份当前 flash

## 一句话结论

**驱动能链接、API 能调用，缺的是"在裸机上下文里把 SD 驱动和 FAT 跑起来"这件事本身。** 先在有 OS 的 SDK 工程里跑通，拿到调用序列，再决定是搬进来还是直接调固件里的实现。