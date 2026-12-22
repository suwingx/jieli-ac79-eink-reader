# tools 目录说明

所有脚本都可以用环境变量覆盖路径，**不需要改代码**。

## 一、环境变量总表

| 变量 | 用在哪 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `AC79_ROOT` | build_inject_bank1 | `D:\NewProject\jieli-ac79` | 工作树根目录，下面几个默认值都从它派生 |
| `AC79_BACKUP` | build_inject_bank1 | `$AC79_ROOT\backup` | 放完整固件备份的目录 |
| `AC79_TMP_DIR` | build_inject_bank1 等 | `$AC79_ROOT\tmp` | 中间产物目录 |
| `AC79_INJECT` | build_inject_bank1 | `$AC79_ROOT\inject` | 注入源码目录 |
| `AC79_TOOLCHAIN` | build_inject_bank1 | `$AC79_ROOT\jl-tc\pi32\bin` | 放着 `clang.exe` / `pi32v2-ld.exe` 的目录 |
| `AC79_M2` `AC79_M3` `AC79_M4` | build_inject_bank1 | `$AC79_ROOT\m2` 等 | 阅读器各阶段源码 |
| `AC79_SRC_IMAGE` | build_inject_bank1 | `$AC79_TMP_DIR\dump_after_update.bin` | 要打补丁的 16 MB 完整备份 |
| `AC79_SRC_APP` | build_inject_bank1 | `$AC79_TMP_DIR\bank1_new_app.bin` | 要打补丁的 bank1 app 镜像 |
| `AC79_FRAMES` | build_inject_bank1 | `$AC79_ROOT\frames.bin` | 预渲染帧文件（旧版图片阅读器才用） |
| `AC79_TEST_FONT` | build_inject_bank1 | `$AC79_TMP_DIR\m1\font16.bin` | 字库 |
| `AC79_TEST_TEXT` | build_inject_bank1 | `$AC79_M2\novel.txt` | 示例文本 |
| `AC79_STOCK` | build_app_slot | 无（必须给） | 基础 16 MB 镜像，也可用 `--base` |
| `AC79_OUT` | build_app_slot | `.\out` | 输出目录，也可用 `--out-dir` |
| `AC79_BOOK_DIR` | mkbook | `.\book` | `vol*.lz4` 和 `vols.h` 的输出目录 |
| `AC79_FONT_TTF` | mkfont16 | `C:\Windows\Fonts\simsun.ttc` | 中文字库源字体 |
| `AC79_FONT_OUT` | mkfont16 | `.\font_out` | 字库输出目录 |
| `AC79_ASCII_TTF` | gen_font8x16 | `C:\Windows\Fonts\consola.ttf` | 8×16 ASCII 字库源字体 |
| `JL_UBOOT_TOOL` | run_jl | 自动在 `third_party/` 找 | [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool) 的目录 |
| `JL_RUN` | flash_chunks / repair_flash / dump_chunks | 同目录的 `run_jl.py` | run_jl.py 的位置 |
| `JL_DEVICE` | flash_chunks / repair_flash / dump_chunks | `jl:WL82` | 设备标识，`jl:` 前缀会动态解析盘符 |
| `AC79_TMP` | 刷机三件套 | 系统临时目录 | 分块临时文件放哪 |

### 典型用法

```powershell
# 假设你把工作树放在 E:\ac79，工具链在 E:\ac79\jl-tc\pi32\bin
$env:AC79_ROOT = 'E:\ac79'

# 做书
$env:AC79_BOOK_DIR = 'E:\ac79\book'
python tools\book\mkbook.py E:\ac79\book\novel.txt

# 编译
$env:AC79_STOCK = 'E:\ac79\backup\ace1s_spiflash_16M.bin'
$env:TESTIMG='1'; $env:TESTENTRY='reader_vol.c'; $env:VOLUMES='1'
python tools\build\build_inject_bank1.py 1 E:\ac79\out\reader.bin

# 备份 / 刷写
python tools\flash\dump_chunks.py E:\ac79\backup\ace1s_spiflash_16M.bin
python tools\flash\flash_chunks.py E:\ac79\out\reader.bin
python tools\flash\repair_flash.py E:\ac79\out\reader.bin
```

## 二、还没做成可配置的脚本

下面这些是**研究用的辅助脚本**，路径仍然写死成作者的工作目录。
它们不是出书/刷机的必经环节，需要时自己改开头几行即可：

| 脚本 | 用途 | 要改的常量 |
| --- | --- | --- |
| `analysis/dis.py` | pi32v2 反汇编（把二进制包成 ELF 再 objdump） | `TC`、输入 bin 路径 |
| `analysis/decode_banks.py` | 解出 bank1/bank2 的明文结构 | `BK` |
| `analysis/check_layout.py` | 校验镜像布局与 CRC | `BK` |
| `analysis/verify_image.py` | 校验生成的镜像 | `BK` |
| `analysis/find_funcs.py` | 在剥离符号的固件里按特征找函数 | `APP` |
| `analysis/find_sd.py` `find_sd_pdata.py` | SD 路线：找 SD 驱动入口 | `APP` |
| `sdk/convert_libs.py` | 杰理 LTO bitcode → 原生对象 | 十几个路径，见文件头 |
| `sdk/autofix.py` | 转换出的对象做兼容性修补 | 同上 |
| `build/build_inject_bank2.py` | **旧方案**（bank2 注入），已被 bank1 取代 | `BK` `TMP` `INJ` `TC` |
| `build/build_sdtest_image.py` | SD 测试 app 的镜像构建 | `BK` `TMP` |

> `build_inject_bank2.py` 保留是为了对照历史：它记录了对 `dir head[2:4]/[4:6]`
> 这两个字段的完整实验结论，以及"为什么最初会失败"的过程。**实际出片用 `build_inject_bank1.py`。**

## 三、依赖

```powershell
pip install crcmod lz4 pillow
```

- `crcmod` —— CRC16（`0x1021` / init 0 / 非反射）
- `lz4` —— 压缩书卷和 payload
- `pillow` —— 生成字库

## 四、工具链

杰理 Windows 工具链，`AC79_TOOLCHAIN` 指向它的 `bin` 目录，里面要有：

```
clang.exe
pi32v2-ld.exe
llvm-objdump.exe
llvm-objcopy.exe
llvm-nm.exe
```

头文件在工具链包的 `pi32v2-include` 目录（构建脚本用 `-I` 引入）。

下载：<https://pkgman.jieliapp.com/s/win-toolchain>
