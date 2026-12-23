# Recho 的 Windows 桌面安装器与启动器

`Recho-Setup.exe` 是本项目自带的 Windows 安装向导兼启动器。它是纯 WPF、`net10.0-windows` 的单文件程序，
除两个编译进去的 MIT 库外没有别的依赖：

| 库 | 用途 |
| --- | --- |
| [LibHac](https://github.com/Thealexbarney/LibHac) 0.19.0 | 读取玩家自己的游戏包（NSP / XCI / NSZ / XCZ）里的 NCA、ExeFS、RomFS，合并更新补丁（BKTR） |
| [ZstdSharp.Port](https://github.com/oleg-st/ZstdSharp) 0.8.7 | 解开 NSZ / XCZ 里 NCZ 的 zstd 压缩 |

安装完成后，同一个程序以 `Recho.exe` 的身份留在安装目录里，负责启动游戏。
第三方许可全文见 `THIRD_PARTY_NOTICES.txt`（打包时随 payload 带入安装目录）。

**这个程序里不含任何游戏数据。** 安装包只装两样东西：本仓库编译出的程序（`eowrecomp.exe`）和它运行时加载的
DLL，外加在玩家自己机器上构建游戏代码用的工具（生成器在 `eowrecomp.exe` 里，编译器是精简过的 `zig`）。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11，x64 |
| 运行时 | **.NET 10 Desktop Runtime（win-x64）** —— 程序是框架依赖发布，不自带运行时 |
| 显卡 | 支持 Vulkan 1.3 的驱动；CPU 需 AVX2 + FMA |

没有装 .NET 10 桌面运行时的话，双击安装包会提示缺少运行时。安装它即可，不需要 SDK。

## 两种游戏文件来源

安装向导里的“游戏文件”可以是下面任意一种：

### 1. 已解包的游戏目录（原有方式）

一个包含以下内容的目录（例如本仓库检出本身）：

- `extracted/exefs/main` —— 1.1.0 游戏程序（build ID `9F221E1AFA65BA54`）
- `extracted/romfs` —— 解包出来的游戏数据
- `build/eowgame.dll` 与 `build/eowgame.dll.id` —— 本仓库编译出的游戏代码

游戏文件原地读取，不复制、不改动。

### 2. 游戏文件包：NSP / XCI / NSZ / XCZ

点“选文件”，选择玩家自己的游戏本体文件（`.nsp`、`.xci`、`.nsz` 或 `.xcz`），然后：

| 字段 | 说明 |
| --- | --- |
| 更新包（可选） | 1.1.0 更新包（`.nsp` / `.nsz` / 合并的 `.xci` / `.xcz`）。只选 1.0.x 本体会提示需要 1.1.0 更新；本体与更新合并在同一个文件里时留空即可 |
| 密钥文件 | 玩家自己的 `prod.keys`。只在内存里交给 LibHac 解开游戏文件，**不会复制、打印或写进任何日志** |

安装时安装器依次做三件事（进度条上会显示当前步骤）：

1. **解包**：解出 `exefs/` 与 `romfs/` 到 `<安装目录>/game/extracted/`（同时写出 `control.nacp`、`icon.jpg`）。
   - NSZ / XCZ 先解压成一份临时 NSP（放在 `game/extracted/.extract/`，完成后删除；峰值多占约 6–7 GB）。
   - 更新包的补丁层（BKTR）叠在本体上，得到 1.1.0 的合并文件；解包后再次核对 `exefs/main` 的 build ID 必须是 1.1.0。
2. **构建游戏代码**：用 `app/` 里自带的 `eowrecomp.exe --prepare`（内置游戏代码生成器 + payload 里的 `zig/`
   编译器、`gamelib-src/`、`eowrecomp.dll.a`）在本机生成并编译出 `eowgame.dll` 与 `eowgame.dll.id`，
   移到 `<安装目录>/game/build/`；同时在数据目录里准备好着色器缓存。首次构建只做一次，视 CPU 而定（本机 16 线程
   约 40 分钟，快些的机器十几分钟），进度条会显示当前步骤。
3. **收尾**：写入设置、安装标记和快捷方式。

安装后的目录结构（包安装方式）：

```
<安装目录>/
  Recho.exe, recho-install.json
  app/                        eowrecomp.exe、DLL、字体，以及 zig/、gamelib-src/、eowrecomp.dll.a、THIRD_PARTY_NOTICES.txt
  game/
    extracted/exefs/          解包出的游戏程序
    extracted/romfs/          解包出的游戏数据
    extracted/.gamebuild/     构建缓存（编译产物，可留可删）
    build/eowgame.dll         本机编译出的游戏代码
    build/eowgame.dll.id
```

磁盘空间：解包并构建一个包安装约需 **12 GB** 可用空间；源文件是 NSZ / XCZ 时临时 NSP 再加约 7 GB。
磁盘不足时向导会在开始前报出需要的与实际可用的 GB 数。构建着色器缓存需要 Vulkan 1.3 显卡（与运行游戏的要求相同）。

内存里的密钥只用于本次解包：安装结束后不保留。`prod.keys` 本身不会被复制到安装目录或数据目录。

## 安装位置能选哪里

安装器按“游戏文件来源”判断哪些位置可以装。同一个文件夹，来源不同时结论也不同：

| 游戏文件来源 | 可以安装到 | 会被拒绝，以及为什么 | 换成什么 |
| --- | --- | --- | --- |
| 已解包的游戏目录（原有方式） | 游戏目录之外的文件夹 | 游戏目录本身或它里面：Recho 的程序会混进玩家的游戏文件里<br>游戏目录的上一级及更上层：游戏文件会被算成安装内容 | 游戏目录之外的独立文件夹，默认建议 `%LOCALAPPDATA%\Programs\Recho` |
| 游戏文件包：NSP / XCI / NSZ / XCZ | 包与更新包所在的文件夹、它的上一级，以及任何空文件夹 | 包、更新包或密钥文件本身：启动器会盖掉玩家的游戏文件 | 包所在的文件夹，或任意空文件夹 |
| 已安装的启动器读自己的 `<安装目录>/game` | 这个安装目录本身，或它下面 `app`、`game` 之外的新文件夹 | `<安装目录>/app`、`<安装目录>/game` 及它们里面：那是这次安装自己的程序与游戏文件 | 安装目录本身，或另建一个独立文件夹 |

本安装自己解包出的 `<安装目录>/game` 不算第一行说的“游戏目录”：已安装的启动器改路径或重装时，它按第三行走。

所有来源都一样的规则：

- 不能是磁盘根目录，也不能是 `Program Files`、`Windows` 等需要管理员权限的位置。
- 路径里不能有符号链接或联接点。
- 不能装在 `<安装目录>/app` 或 `<安装目录>/game` 里面：那里的文件会被覆盖，或被卸载一起删掉。
- 不是 Recho 安装目录的文件夹里已经有 `app` 或 `game` 时会被拒绝，因为安装会覆盖它们。
- 不在上表“可以安装到”一列里的文件夹必须是空的。

从包安装的 Recho 把游戏文件留在 `<安装目录>/game/`，启动器也把它当作游戏目录来读；这是正常的安装形态，不是配置错误。
已安装的启动器里“保存设置”“更改路径”走同一套规则，命令行安装的 `--dest` 也一样。

## 安装后游戏数据放在哪

- 存档、设置、字体缓存、着色器缓存放数据目录：`DataDir/saves`，`DataDir` 默认是 `%LOCALAPPDATA%\Recho\data`。
- 目录方式安装：游戏文件留在玩家选的目录，安装器只读它们。
- 包方式安装：游戏文件在 `<安装目录>/game/`，属于这次安装的一部分。
- 没有旧版数据迁移步骤：新装就是新装，旧目录不会被搬过来，也不会被删掉。

卸载只移除安装目录里的程序、快捷方式和安装标记；**包方式安装的游戏文件（`<安装目录>/game/`）会一并删除**（确认框里
会写明），目录方式安装的源目录与数据目录（含存档）原样保留。

## 命令行

安装器也支持无窗口安装，供脚本与测试使用（输出 `progress <0..100> <说明>`，最后一行 `ok` 或 `error <原因>`）：

```powershell
Recho-Setup.exe --install --source <目录或本体包> [--update <更新包>] [--keys <prod.keys>] `
    --dest <安装目录> [--shortcut 0|1]
```

- 退出码：0 成功，1 校验或安装失败（原因在最后的 `error` 行），2 参数错误。
- 设环境变量 `RECHO_TEST_ROOT=<目录>` 时，数据目录与快捷方式都写在该目录下（不碰真实的 `%LOCALAPPDATA%` 与桌面/开始菜单），
  方便做隔离测试。

## 界面语言

界面文字有十种语言：简体中文（源文本）、繁體中文、English、日本語、한국어、Español、Français、Deutsch、
Português (Brasil)、Русский。窗口默认跟随 Windows 的显示语言，也可以在右上角的语言框里切换，或用 `--lang <代码>`
（或环境变量 `RECHO_LANG`）指定，例如 `--lang ja`。玩家的选择存在 `<数据根目录>/ui.json`（设了 `RECHO_TEST_ROOT`
时就在该目录下）。在已安装的启动器里切换界面语言时，`larecomp.ini` 的 `language` 行会同步写成同一语言（游戏文本
与游戏内菜单的语言）；游戏内菜单的 Language 行之后仍可单独修改，启动器不会覆盖它。

文字在 `Strings.cs` 里按简体中文源文本查表，表是 `lang/<代码>.json`（嵌入程序）。新文字用 `Strings.T("…")` /
`Strings.F("…", …)` / XAML 的 `{local:T '…'}`；`python tools/desktop_strings.py check` 列出各语言表缺的、多了的、
占位符不一致的条目，`merge <代码> <json>` 把译文并进表。没有译文的键显示中文原文。

## 升级已有安装

安装位置已经是一个旧的 Recho 时，界面会自动进入升级模式：游戏文件那几行收起，按钮变成「开始升级」，并在下面写明
`检测到已有安装 <旧版本> → 升级到 <新版本>`。升级**不需要再选游戏文件**——直接用 `<安装目录>/game/extracted` 里
上一次安装解包好的游戏文件，只把游戏代码用新程序重新编译一遍（`eowrecomp --prepare`，缓存命中时通常 1–2 分钟，
生成器变过则是完整编译）。存档、设置、DLSS 组件都不动。

想换成别的游戏文件时，照常点「选目录」或「选文件」，就会退出升级模式、按新选的游戏文件安装。

命令行同样的行为：`--dest` 指向已有安装且不给 `--source` 就是升级。

```powershell
Recho-Setup.exe --install --dest <旧的安装目录> --shortcut 0
```

`--upgrade` 可以显式要求升级（此时给了 `--source` 也不读它）。目标目录里没有安装、或 `<安装目录>/game` 的游戏文件
不完整时，会拒绝并提示重新选择游戏文件。

## 自己打包

先编译游戏本体，再准备游戏代码编译器，再打包：

```powershell
make -j4 GEN=generated-eow
tools/fetch_zig.sh                      # 一次性：下载固定版本的 zig 到 build/zig
tools/zig_slim.sh -O1 -g0 -fno-strict-aliasing -Wno-return-type -Wno-unused-label -fvisibility=hidden -mllvm -disable-licm-promotion -march=x86-64-v3
                                        # 一次性：精简成 build/zig-slim（Makefile dist 用的同一组 GENFLAGS）
powershell -ExecutionPolicy Bypass -File tools/desktop/package.ps1 `
    -HostExe build/eowrecomp.exe -OutputDir build/desktop
```

`-OutputDir` 里只会写出一个文件：`Recho-Setup.exe`。其它内容不会被改动。
`dotnet publish` 首次还原需要能访问 NuGet（LibHac 与 ZstdSharp.Port）。

打包脚本会把以下内容放进 payload：

- `eowrecomp.exe` 与它导入的 DLL（规则同以前）；字体、许可文件；
- `zig/`（来自 `-ZigDir`，默认 `build/zig-slim`）、`gamelib-src/`（`runtime/cpu.h`、`simd.h`、`simd_fp.h`、
  `gamelib.h`、`tools/gamelib_entry.c`）、`eowrecomp.dll.a`（与 `HostExe` 同目录）——`runtime/gamebuild.c` 需要它们；
- `THIRD_PARTY_NOTICES.txt`。

打包过程的中间文件全部落在 `build/desktop/<时间戳-随机串>/` 下（`stage-*`、`publish-*`、`artifacts-*`、`payload-*.zip`），
`build/` 已被 git 忽略。**每次打包都用一个新的唯一目录**，不会递归删除上一次的产物，可以随便重复打包来对比。

### 参数

| 参数 | 说明 |
| --- | --- |
| `-HostExe` | 必填。本仓库编译出的 `eowrecomp.exe`（同目录需有 `eowrecomp.dll.a`） |
| `-OutputDir` | `Recho-Setup.exe` 的输出目录，默认 `build/desktop` |
| `-UcrtBin` | MSYS2 UCRT64 的 `bin`，默认 `D:/DevEnv/msys64/ucrt64/bin` |
| `-DlssDll` | 可选。玩家自己已有的 `nvngx_dlss.dll` 副本；不给就打包成不带 DLSS 的版本 |
| `-ExtraBin` | 额外的 DLL 搜索目录，默认 `build/deps-win/bin` |
| `-ZigDir` | 精简后的 zig 编译器目录，默认 `build/zig-slim` |
| `-WorkDir` | 本次打包的暂存目录，默认 `build/desktop` |
| `-LocalOnly` | 见下节，**仅限个人本机使用** |

### `-LocalOnly`：只给自己用的打包

默认情况下，如果程序的依赖里出现了 GPL 编解码库（`xvidcore.dll`、`libx264`、`libx265`、`postproc` 等），
打包会**直接报错停止**——这样的包不能分发。要做严格个人的、不分发的包时，加 `-LocalOnly`：

```powershell
powershell -ExecutionPolicy Bypass -File tools/desktop/package.ps1 `
    -HostExe build/eowrecomp.exe -OutputDir build/desktop -LocalOnly
```

此时脚本会从本机的 UCRT64 目录取用这些库，并：

- 在控制台打印警告，列出被收进包里的 GPL 库；
- 如果确实收了这些库，在 payload 里写一个 `LOCAL-ONLY.txt`，说明这个包不得转交、发布或上传。

**加 `-LocalOnly` 打出来的包只能自己在这台机器上用，不得以任何形式分发。** 需要给别人用的包，请用
`make deps-windows` 产出的 LGPL 依赖，并且不要加这个开关。

## 打包时的常见问题

- **报“not found on this machine: xxx.dll”**：程序依赖了本机找不到的 DLL。多数是 UCRT64 目录不对，或该用 `-ExtraBin`
  指向 `build/deps-win/bin`。Windows 自带的系统 DLL（`bcryptprimitives.dll`、`DWrite.dll`、`USP10.dll` 等）已列入白名单，
  不会被打进包里。
- **报缺 `SDL3.dll` / `libshaderc_shared.dll`**：`-UcrtBin` 指向的目录里没有这两个，检查 MSYS2 安装。
- **报“the game code compiler is missing”**：先跑 `tools/fetch_zig.sh`，再按上面打包一节里的命令跑 `tools/zig_slim.sh`。
- **报“eowrecomp.dll.a not found next to HostExe”**：`eowrecomp.exe` 没在本仓库链接过（`make -j4 GEN=generated-eow` 会同时产出它）。
- **报“a GPL codec library … would be in the payload”**：见上一节的 `-LocalOnly`。正常情况下应该改用 LGPL 依赖。
- **报 `dotnet publish failed`**：确认 `dotnet --version` 是 10.x，并且能访问 NuGet（首次还原需要）。

## 相关文件

| 文件 | 作用 |
| --- | --- |
| `package.ps1` | 打包脚本：收集程序、DLL、zig 与构建游戏代码的头文件/导入库，生成 payload、发布单文件安装器 |
| `Recho.csproj` | WPF 前端工程，把 payload 作为嵌入资源打进去 |
| `Engine.cs` | 安装/启动逻辑：校验游戏文件、解包与构建、写设置、启动游戏、卸载 |
| `SwitchPackage.cs` | NSP / XCI / NSZ / XCZ 读取：密钥、CNMT、控制数据、NCZ 解压、解包 ExeFS/RomFS（LibHac） |
| `MainWindow.xaml(.cs)` | 安装向导与启动器界面（文字经 `Strings.cs` 查表，十种语言） |
| `Strings.cs` | 界面文字表与语言选择（`--lang` / `RECHO_LANG` / `ui.json` / 系统语言），`UiPrefs` 存玩家选的语言 |
| `lang/*.json` | 十种语言的界面文字表（键是简体中文源文本），`python tools/desktop_strings.py check` 检查缺漏 |
| `Landscape.cs` | 窗口背景绘制 |
| `THIRD_PARTY_NOTICES.txt` | 随包附带的第三方许可说明（LibHac、ZstdSharp、nx_extract、zig） |
