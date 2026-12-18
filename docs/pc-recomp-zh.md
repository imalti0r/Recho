# 《塞尔达传说 智慧的再现》Windows PC 静态重编译方案

验收报告与复测命令见 [pc-acceptance-zh.md](pc-acceptance-zh.md)。

## 结论

Windows x64 上使用 Vulkan 1.3 与 MSYS2 UCRT64 clang 构建 ReTri v0.2.2，与上游验证路径一致。无游戏数据的构建与命令行已通过，带数据生成与进入游戏尚未验证。8K 与 240 Hz 只在离屏原型和显示器能力上做过有限测量，不构成性能承诺。

## 1 基线与许可

固定版本 ReTri v0.2.2，提交 `2f2ff54bd4b9d184d1c778e5b3850bf577ff693c`。见[源码](https://github.com/peiikai/ReTri/tree/v0.2.2)与[发布页](https://github.com/peiikai/ReTri/releases/tag/v0.2.2)。

许可证为 MIT，Copyright (c) 2026 Peiikai。分发二进制须随附许可证与版权声明，不得暗示任天堂授权。仓库与产物都不含游戏文件。

工具链按 [BUILD-windows.md](BUILD-windows.md) 准备，UCRT64 提供 `clang`、`lld`、`make`、`SDL3`、`FFmpeg`、Vulkan loader 与 headers、`shaderc`、VMA、validation layers。行尾必须为 LF，`core.autocrlf=false`，已检出文件需重新检出才生效。

## 2 构建步骤

上游只接受玩家本地已提取的 exefs 与 romfs 目录，放在 `extracted/` 下。它不接受 NSZ 或其它打包格式的直接输入，也不提供获取方式。生成与编译分两步，顺序不能合并。

1. 生成 C 代码

   ```bash
   make gen GEN=generated-eow
   ```

2. 编译链接

   ```bash
   make -j4 GEN=generated-eow
   ```

第二步产出 `build/eowgame.dll`。无数据构建已实测成功，产出 `build/eowrecomp.exe`，`--help` 退出码 0 且无警告。三条 unused variable 警告只出现在编译阶段，与运行无关。

数据边界有两层。仓库与产物不含游戏文件，exefs 与 romfs 只存在于玩家本地。`eowgame.dll` 由玩家数据在本机生成，按机器各生成一次，不进版本库。构建时在库旁写一个 id 文件，运行时比对不符即拒绝加载，换版本必须重新执行第一步。

## 3 版本识别与隔离

`runtime/game_addresses/games.h` 按 `exefs/main` 的 build ID（偏移 `0x40..0x53`）选行，四行对应 1.0.0、1.0.1、1.0.2、1.1.0，未知 build ID 直接拒绝。

- 1.1.0 为主目标，新 SDK 带来 DT_RELR、仅 GNU hash、`svcGetInfo` 28、`IApplicationFunctions` 210。
- 1.0.0 只作回归构建，确认版本识别与补丁断言未回归。
- 1.1.0 的 `ASPECT_SITE_21..25` 在表中为 `0x0`，`runtime/gen/patches.cpp` 的 `build_other_patches` 有意跳过取值为 0 的地址。这是已处理的分支，不是启动阻塞。
- 存档存在版本差异，1.0.x 为 `0x9d70` 字节，1.1.0 为 `0xad80` 字节，Ui 块 v2 为 `0x3070`。每个版本使用独立的 `--data-dir`，save、cache、`larecomp.ini`、fonts 一并隔离。
- 回滚做法是同时换回旧版本与旧 `--data-dir`，缓存与存档不跨版本合并。

## 4 架构与关键位置

- `runtime/nvn/` 记录 NVN 绘制指令，`maxwell/translate.c` 把着色器翻译为 GLSL 交给 `shaderc`，`vulkan/` 后端负责执行。Metal 只服务 macOS 与 iOS，本方案不要求两端对齐。
- `runtime/gen/patches.cpp` 的 `build_other_patches` 是 EoW 补丁唯一入口，每条补丁断言原指令字，错址立即报错。
- `runtime/nvn/pace.c` 规定 60 fps 模式每帧一个世界步，30 fps 模式每帧两个世界步，两种模式的名义世界步频都是 60 步每秒。

## 5 8K 与 240 Hz 的边界

三个层级必须分开，内部渲染是游戏实际绘制的像素，输出是呈现给窗口的图像，面板是显示器物理像素。

- 4x 档名义为 1080 行乘 4，但 EoW 的 3D 基准是 1408x792，`runtime/nvn/output_scale.c` 用 1080/792 反算，16:9 下 4x 的实际 3D 目标是 7680x4320。
- `16384` 是 `output_scale.c` 中的软件纹理上限，与 GPU 规格上限是两件事。超宽比例配高档位时，标称档位会被按比例裁小，裁剪会在日志里写一行 `[scale]`，不再是静默截断。
- 240 Hz 意味着每次刷新 4.167 ms，这是呈现预算而非逻辑预算，不保证一帧能在该预算内完成。**这个构建不生成中间帧**：世界固定每秒 60 步，帧率行只到 60，所以高刷新显示器上看到的是游戏自己的 60 帧。

## 6 实测与推演

| 项目 | 状态 | 说明 |
|---|---|---|
| 无数据构建与 `--help` | 实测 | 退出码 0，产物 `build/eowrecomp.exe` |
| 8K 离屏 RGBA8 清屏与回读 | 实测 | RTX 5080，驱动 621.40，33,177,600 像素，0 处不一致 |
| 当前显示器 | 实测 | 报告 3840x2160@160 |
| 带数据生成与进入游戏 | 未测 | 需玩家本地数据 |
| 物理 8K240 输出 | 未测 | 未测得真实 240 Hz |
| RTX 5080 的 DP2.1b 上限 | 厂商标称 | DSC 下最高 8K165，见 [NVIDIA 规格页](https://www.nvidia.com/en-us/geforce/graphics-cards/50-series/rtx-5080/) |

8K 离屏结果只证明该尺寸的离屏分配与回读可用，不涉及游戏渲染。

## 7 放大能力现状

本版本在 Windows/Vulkan 上**已经画出来的**放大只有两级，`UPSCALE_BILINEAR` 与 `UPSCALE_FSR1`（空间域 EASU 加 RCAS）。

设置里的放大项现在列出 `native`、`bilinear`、`metalfx`（macOS 的 MetalFX，Windows 上映射到 FSR 1）、`fsr1`、`fsr-temporal`、`dlss`、`dlaa`，并可用 `LARECOMP_UPSCALER` 覆盖本次运行；实际运行的模式与请求的不同时，菜单会显示运行中的模式和原因。但 `fsr-temporal`、`dlss`、`dlaa` 目前**没有实现**：没有引入 Streamline 或 FidelityFX 的任何文件，也没有调用它们；本游戏没有运动矢量，所以每个时域模式都以 `no-motion` 被拒绝。超分契约与判定引擎、能力探测、场景/HUD 边界状态机已经就位并有单元测试，但这些只写日志，不改变画面。细节与里程碑见 [pc-upscaling-zh.md](pc-upscaling-zh.md)。

## 8 验收条件与下一步

- G0 已完成，无数据构建与 `--help` 通过。
- G1 带本地数据执行第一步后单独编译，产出 `build/eowgame.dll`。验收条件为 1.1.0 通过版本识别，补丁断言无失败，日志无 `main+0x` 崩溃行。
- G2 Vulkan 渲染正确性，逐场景对照，驱动差异按 `runtime/nvn/vulkan/exec.c` 的 per-GPU 默认值处理。
- G3 4x 与高刷新呈现，需实机帧时间。
- G1 未通过前不开展 G2、G3 的性能工作。每步使用独立 `--data-dir`，测试时用 `LARECOMP_NO_AUDIO=1` 静音。
- 回滚随时可用，退回上一个已通过的阶段，同时换回配套的 `--data-dir` 与 `eowgame.dll`，不混用新旧存档。

## 9 相关文档

- 构建细节见 [BUILD-windows.md](BUILD-windows.md)
- 架构总览见 [architecture.md](architecture.md)
- 调试开关见 [debug-hooks.md](debug-hooks.md)
