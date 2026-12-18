# Windows x64 Vulkan 验收报告与复测命令

方案与版本基线见 [pc-recomp-zh.md](pc-recomp-zh.md)，超分与放大的插入点见 [pc-upscaling-zh.md](pc-upscaling-zh.md)。

## 结论

本检出可以用一条命令跑完当前可自动化的 PC 侧检查，本机十一项全通过。这些检查只覆盖一个真实离屏 Vulkan 探针、三个纯 Python 的模型与离线检查（`upscale`、`motion`、`frame`），以及七个编译并运行生产代码的单元套件（`pace`、`pacing` 与其余五项）。它们自己都不证明游戏画面已经在 Vulkan 上正确显示。

DLSS 这一轮在本检出既**构建**通过、也在**游戏里重跑过**。带 NGX 头文件目录的
`make -j8 DLSS_NGX=... build/eowrecomp.exe` 在本机链接出 `build/eowrecomp.exe`（32,393,728 字节），只有 3 条无关的
unused 警告，`--help` 退出码 0（`--help` 需要 MSYS2 UCRT64 的 `bin` 在 PATH 里，否则缺 SDL3 直接退出）。

游戏内的数字来自这个构建：RTX 5080 / Windows / 1.1.0 / Vulkan，1920x1080 渲染到 3840x2160 输出（1x 内部尺寸），
4K 120 / 160 Hz 目标，两轮都用 `--video-ini` 走菜单那条路，各 4700 帧、各 4316 次成功的 DLSS 源合成，稳定游玩段
700 个输入帧配 700（120 Hz）/ 1167（160 Hz）个中间帧，均无重复，暂停物品界面已排除（4.5 节）。颜色分级改由游戏合成
完成之后，早前偏白的问题不再出现；影子闪烁在首个房间的截图里未再出现，其它场景未核对（4.6 节）。这是默认关闭的
实验路径，不声称发布质量。

游戏画面另外用一次脚本化运行看过：1.1.0 在 Vulkan 上进首个房间、走动、开合物品界面，所取 12 个帧位的日志与截图一致，`[sb]` 4700 帧无重复，退出码 0，无崩溃（4.2 节）。这一次只覆盖一个场景，其它房间与全部特效、物理显示器输出、8K240 仍未测，本文不含性能承诺。DLSS 的合成时路径另有 4.5 节的运行。

## 1 复测命令

在仓库根执行。

```bash
python -B tools/check_pc.py
```

本机环境为 Windows x64、Python 3.14.3、Vulkan 1.3 驱动；继承的 PATH 里没有 clang，runner 因此把 MSYS2 UCRT64 的
`bin` 追加到 PATH 末尾（`D:\DevEnv\msys64\ucrt64\bin\clang.exe`，继承的 PATH 顺序不变），未做任何安装。

| 步骤 | 依赖 | 性质 |
|---|---|---|
| display | clang 与 Vulkan 驱动 | 真实 GPU 离屏帧 |
| upscale | 仅 Python | 超分决策模型 |
| motion | 仅 Python | 运动矢量离线比对（`pc_motion.py`） |
| frame | 仅 Python | 帧元数据离线比对（`pc_frame.py`） |
| pace | clang | `pace.c` 模拟帧 |
| pacing | clang | `pace.c` 的 90 / 120 Hz 节奏，模拟时钟 |
| decide | clang | 超分契约的判定，`upscaler_decide.c` |
| probe | clang | 能力探测，`upscale_probe.c` |
| settings | clang | `settings.c` 的放大项、覆盖与状态行 |
| boundary | clang | 场景/HUD 状态机，`scene_boundary.c` |
| 8k | clang | `output_scale.c` 的档位与无尺寸 drawable |

后七步编译生产文件并运行，因此也需要 clang；与前面一样，它们不碰 GPU、不碰窗口、不读游戏文件。`motion` 与 `frame`
是纯 Python 的两步，只读命令行给出的 JSON 文档，既不导出帧也不比对游戏自身的矢量。`frame` 不需要编译器和驱动，
`--quick` 与全量跑的是同一套用例。十一步的顺序固定，原有步骤的行为未改（`pacing` 这一步在 `pace` 之后）。

退出码 0 表示全部通过，1 表示失败、缺脚本或超时，2 表示参数错误。`--quick` 用 1920x1080 跑同一套判据，`--only` 可只跑单步（`--only decide --only boundary`，`--only motion`、`--only frame` 单独跑离线比对）。

`pacing` 也可以单跑，它只编译生产 `runtime/nvn/pace.c` 并驱动它的 90 / 120 Hz 节奏（模拟时钟，不碰显示）：

```bash
python -B tools/test_pc_pacing.py        # 9 例：90 / 120 各十秒、切档、两处卡顿、赶不上档位、旧档位 30 / 45 / 60
python -B tools/test_pc_pacing.py -v     # 外加节奏器自己的 [pace] 日志行
```

它判的是槽位与周期：每帧落在 `锚点 + n × (1 秒 / 档位)` 上、一帧一个槽、切档立刻从新网格起步、卡顿跳过的槽位不再补、
旧档位仍由模拟 vsync 配速。它**不**证明游戏在世界里的速度没变，实测结果见 4.7 节。

`motion` 也可以脱离 runner 单跑，给一份 JSON 文档即可：

```bash
python -B tools/pc_motion.py samples.json          # 退出码 0 全有效、1 有无效矢量、2 文档或参数被拒
python -B tools/pc_motion.py samples.json --json
```

文档格式、每个拒绝原因的含义和这一步的边界见 [pc-upscaling-zh.md](pc-upscaling-zh.md) 的「运动矢量离线比对」一节。它只判文档里的数字，不证明游戏已经产出矢量。

`frame` 同理，给它一份帧文档（颜色、深度、运动三份输入各自的帧号与尺寸）：

```bash
python -B tools/pc_frame.py frame.json             # 退出码 0 帧有效、1 无效、2 文档或参数被拒
python -B tools/pc_frame.py frame.json --json
python -B tools/pc_frame.py - --tolerance 0.05     # 文档从 stdin 读
```

它先判三份输入是否同帧同尺寸，再把运动样本交给 `pc_motion.py` 判，所以两套原因名一致。格式与边界见
[pc-upscaling-zh.md](pc-upscaling-zh.md) 的「帧元数据离线比对」一节。

## 2 证据标签

| 标签 | 含义 |
|---|---|
| 真实 GPU | 本机执行并回读字节，对象是离屏图像 |
| 游戏内实测 | 本机运行游戏，日志与截图对照；单场景单次观察，不是基线 |
| OS 枚举 | 操作系统报告的模式表，非本机测量 |
| 模拟 | 纯算术、模拟帧或离线文档比对，未接触 GPU、窗口、游戏 |
| 未测 | 本检出没有任何运行证据 |

## 3 本机结果

| 项目 | 标签 | 结果 |
|---|---|---|
| 7680x4320 RGBA8 清屏与拷贝 | 真实 GPU | 33,177,600 像素，0 处不一致，hash 0xa774e6cfd776a325 |
| 反向用例 | 真实 GPU | 破坏回读、跳过拷贝、未通告元组均被正确拒绝 |
| GPU | OS 枚举 | RTX 5080，驱动 621.40，Vulkan 1.4.357 |
| 显示器 | OS 枚举 | 181 个模式，主模式 3840x2160@160，8K 与 240 Hz 计数均为 0 |
| 模式切换 | 真实 GPU | 未发生，探针声明物理测试未做 |
| upscale | 模拟 | 20 例通过，含非法尺寸、运动帧不匹配、SDK 失败、重置恢复 |
| motion | 模拟 | 20 例通过，含符号翻转、输出像素缩放、归一化单位、jitter 污染、非有限数、坏样本、CLI 退出码 0/1/2 |
| frame | 模拟 | 19 例通过，含三份输入齐全、uint64 帧号全域、缺输入与坏元数据、跨帧输入、尺寸不符、运动样本交给 `pc_motion.py`、`--tolerance` 覆盖、stdin、CLI 退出码 0/1/2 |
| pace | 模拟 | 20/20 模拟帧通过 |
| pacing | 模拟 | 9 例通过：90 / 120 各十秒、120→90→60→120 切档、120 的 50 ms 与 90 的 20 ms 卡顿、120 下每帧 12 ms 工作、旧档位 30 / 45 / 60 |
| decide | 模拟 | 9 组用例通过：SDK 四种缺口、DLAA 仅原生、非正尺寸拒绝、运动/深度缺失与跨帧、首帧与剪辑重置历史、回落链终点 |
| probe | 模拟 | 8 组用例通过：空目录、零字节文件、可加载但无技术、无导出、两处半装、程序旁目录、`sdk-failed`、日志行数 |
| settings | 模拟 | 102 例通过，含放大项取值往返、`LARECOMP_UPSCALER` 覆盖与结束、状态行 |
| boundary | 模拟 | 12 组用例通过：尺寸规则、正常帧、无合成、暂停背景、动态分辨率、HUD 后全屏特效、跨帧输入、新帧号、末次输入优先、64 位帧号、HUD 与有效性互不影响、`sb_reset` |
| 8k | 模拟 | 23 例通过，含 16:9 / 21:9 / 32:9 档位、4x 为 7680x4320、16384 裁剪必须留日志、无尺寸 drawable、Dynamic 上下限、240 Hz 中间帧数 |
| 场景/HUD 边界（游戏内） | 游戏内实测 | 4700 帧、12 个 `SHOT_AT` 帧位加 1 个窗口截图：走动帧确认合成且 `hud=1`，暂停帧 `confirmed=0`，恢复后同一位置继续，退出码 0（4.2 节） |
| DLSS 真绑定构建（`DLSS_NGX`） | 模拟 | `build/eowrecomp.exe` 链接成功，3 条无关 unused 警告，`--help` 退出码 0；**只证明能编译能链接** |
| 合成时 DLSS 路径 | 游戏内实测 | 代码在 `exec.c up_composite_dlss`，默认关闭（菜单的「DLSS（实验性）」写 `dlss_experimental = 1`，或 `LARECOMP_DLSS_EXPERIMENTAL=1`，后者优先且只对本次运行有效）。本检出已重跑：1080p→4K，120 / 160 Hz 两轮各 4700 帧、各 4316 次源合成成功（4.5 节）；实验路径，不是发布质量 |
| DLSS 的菜单入口 | 游戏内实测 | Windows EoW：设置 → 画面 → 实验性（`menu.mm` 里画面页 Video 的标签 ID 是 0，通用页 General 是 11）。DLSS（实验性）= 关 / 开（`dlss_experimental = 0/1`，重启生效），DLSS quality = Auto / DLAA / 质量 / 均衡 / 性能 / 极致性能（`dlss_quality = 0..5`，立即生效）；还要 Upscaler 选 DLSS、Resolution 选输出尺寸（4.6 节） |
| 墙与地板交替明暗 | 历史记录 | 中间帧的重放与录制帧用了不同的矩阵。中间帧机制已整块删除，这条现象不可能再出现；`gwc` 的 GPU 副本现在对所有 stage 生效（4.6 节） |

离屏结果只证明该尺寸的分配、清屏与回读可用，不涉及游戏渲染。所有模型与单元套件从不加载 SDK，也从不驱动 GPU，全程没有 SDK 调用。表中「场景/HUD 边界（游戏内）」一行不属于 `tools/check_pc.py` 的十一步，它是 4.2 节那次游戏内运行的结果；表末的 DLSS 构建、游戏内路径、菜单入口与影子闪烁几行，列在这里是为了把同一台机器上的证据放在一起，它们的标签已经写明性质。`pacing` 是模拟时钟上的节奏算术，不是显示测量，也不是游戏速度的证据。

## 4 游戏内数字

### 4.1 帧率观察

单台机器（RTX 5080，驱动 621.40，Vulkan 1.4.357，游戏版本 1.1.0）的一次观察，标签为「游戏内实测」，但只是单次观察，不是基线：

| 项目 | 结果 |
|---|---|
| Match display，3840x2160 | 60.0 fps |
| 4x 档，内部 7680x4320 | 14 到 17 fps |

两行说明的是同一件事：把内部渲染提到 8K 不可行，8K 输出需要低内部分辨率加时域超分。本机显示器没有任何 8K 或 240 Hz 模式，所以 8K 只验证到离屏分配，240 Hz 只验证到调度模型。

### 4.2 脚本化游戏内验证（本机实测）

这一节的每一行都来自本机实际运行，不是模型推算。环境：Windows x64，ReTri 0.2.2，游戏版本 1.1.0，Vulkan 后端，
RTX 5080，Vulkan 1.4.357，1280x720，全新 LF 检出的构建产物，独立新建存档（不读玩家已有存档）。每次启动都用一个
`LARECOMP_SAVE_DIR` 指向的空存档目录（放在 `output/save` 下，每次运行前新建），否则第二次启动会直接进标题画面，
拿不到下面这些帧。

构建说明：行尾必须是 LF。CRLF 检出会让 `GAMELIB_ID`（`Makefile` 把生成器与头文件哈希进去）与库自己的 `.id` 文件
不符，运行时因此拒绝加载；这是检出的行尾问题，不是配置项，所以**没有**用任何覆盖开关绕过它。

一次运行，不重启进程：

```
LARECOMP_SB_TRACE=1
LARECOMP_INPUT=3650:STICK_RIGHT:35,3900:PLUS:6,4200:B:6,4400:STICK_LEFT:40
LARECOMP_SHOT_AT=2400,3550,3600,3690,3850,3950,4050,4100,4250,4350,4450,4550
LARECOMP_WINDOW_SHOT=4700
LARECOMP_EXIT_AFTER_SHOT=1
```

结果：日志给出 4700 条 `[sb]` 行，帧号 0 到 4699 连续且无一重复，进程以退出码 0 结束，日志没有崩溃行。

| 帧 | 日志（`[sb]`） | 人工看图 | 结论 |
|---|---|---|---|
| 2400 | `confirmed=1 target=5 width=1408 height=792 hud=0` | 首个房间场景已画出，此时没有 HUD | 启动进入世界正常 |
| 3600 | `confirmed=1 target=5 width=1408 height=792 hud=1` | 角色在画面中央，场景与 HUD 都在 | 合成被确认，场景纹理 1408x792 |
| 3850 | `confirmed=1 target=5 width=1408 height=792 hud=1` | 角色已右移，场景与 HUD 都在 | 移动后仍确认到同一合成目标 |
| 3950 | `confirmed=0 hud=0 target=0` | 物品界面打开，场景被暂停背景取代 | 暂停帧不被当成合成 |
| 4100 | `confirmed=0 hud=0 target=0` | 物品界面仍在 | 暂停期间持续不确认合成 |
| 4350 | `confirmed=1 target=5 width=1408 height=792 hud=1` | 角色回到暂停前的位置，场景与 HUD 都恢复 | 恢复后无残留或冻结帧 |
| 4550 | `confirmed=1 target=5 width=1408 height=792 hud=1` | 角色左移，场景与 HUD 都在 | 恢复后仍正常走动 |

同一轮还取了 3550、3690、4050、4250、4450 五个帧位用于连续性核对，它们没有单独的结论，所以不在这张表里列数字。

三条读法，避免误读这张表：

1. `width=1408 height=792` 是场景纹理的着色尺寸；1280x720 是窗口截图的尺寸。这两组数字都不能说明合成渲染目标
   本身多大——日志里的窗口尺寸和 `target=5` 这个编号都不带目标尺寸，所以本表不对目标尺寸下任何结论。
2. 暂停两帧的 `target=0` 是「这一帧没有确认合成」的写法，不是「合成到目标 0」。状态机只认一笔无混合、全屏、
   采样被呈现纹理的 draw，暂停背景不满足，于是整帧如实报 0。
3. `hud=1` 只在确认合成之后才可能为 1，所以 3600、3850、4350、4550 的 `hud=1` 同时证明了「先场景、后 HUD」这个顺序。

人工看图只看角色本身：3600 角色在中央，3850 角色右移，4350 角色回到暂停前的位置，4550 角色左移。截图不足以
判定相机是否移动，所以本节不对镜头运动下结论。

**这条验证的边界**：它证明 M1 的边界状态机在这一个场景（首个房间、走动、开合物品界面）里与画面一致，不证明
全部特效（烟雾、火焰、水面、后处理）、其它房间、性能或 8K，也不证明 M2 的运行时导出端存在。M2 仍然只有两个离线
检查器。

### 4.3 批量复测脚本与它不能替代的东西

`tools/check_pc_ingame.py` 把同样的运行做成可重复的：它把 exe 与 `eowgame.dll` 拷到 `--output` 下，用独立的
`--data-dir`、`LARECOMP_SAVE_DIR` 指向的存档目录与一份临时设置文件（`larecomp-test.ini`），每帧单独启动一次，写
`logs/`、`shots/` 与 `report.txt`：

```bash
python -B tools/check_pc_ingame.py --source-root <原始数据树> --output <scratch> \
    --frames 3601,3851,4101,4351,4551 --input "3650:STICK_RIGHT:35,3900:PLUS:6,4200:B:6,4400:STICK_LEFT:40"
```

两点必须说清楚，否则会读错结果：

- **它每帧都重新启动进程**，所以帧号要写成「目标帧 + 1」：`WINDOW_SHOT=N` 在 `device.c` 里判的是
  `frame + 1 == N`，写出的正是第 N-1 帧；而 `SHOT_AT` 判的是 `frame == N`，写的是第 N 帧。上面 4.2 那张表用
  `SHOT_AT`，所以表里的帧号就是实际帧号。
- **退出码不是通过结论**。脚本自己会判版本行、崩溃行、截图尺寸与 `[sb]` 帧号，但它在报告里明写「通过的是自动化
  证据」，暂停与恢复必须人看。本节 4.2 的结论来自人工看图加日志对照，不是脚本退出码。

### 4.4 高刷新与超分的一次长序列

同一脚本新增几个参数，把「一次启动跑完整条序列」也做成可重复的：

```bash
python -B tools/check_pc_ingame.py --source-root <原始数据树> --output <scratch> \
    --window 3840x2160 --hz 160 --upscaler fsr1 --resolution 1x \
    --shot-at 3600,3850,4100,4350,4550 --mid-shot 3665 \
    --input "3650:STICK_RIGHT:35,3900:PLUS:6,4200:B:6,4400:STICK_LEFT:40"
```

| 参数 | 环境变量 / 写入 | 读什么 |
|---|---|---|
| `--window WxH` | `LARECOMP_WINDOW` | 日志自己的 `[vk] swapchain WxH, N images, mode` 行：驱动真正给出的尺寸。窗口要了 3840x2160 而 swapchain 不是这个尺寸，判失败 |
| `--hz 30\|45\|60` | 写临时设置文件的 `fps_cap`（`--video-ini` 时）；物理帧率上限 | `[vk] ... fps` 行：稳定后的实际帧率 |
| `--upscaler fsr1\|dlss` | `LARECOMP_UPSCALER`；加 `--video-ini` 时写设置文件的 `upscaler` | `[scale-real]` 行的 `requested` / `active` / `reason`；请求了 dlss 却画 fsr1 时判失败并给出原因 |
| `--resolution 2160p` | 临时设置文件里的 `resolution`（`match`、`720p`、`1080p`、`1440p`、`1620p`、`1800p`、`2160p`） | `[scale-real]` 的 `in=WxH` / `out=WxH`：渲染与输出尺寸 |
| `--dlss-quality N` | 临时设置文件里的 `dlss_quality`（0 auto、1 DLAA、2 质量、3 均衡、4 性能、5 极致性能） | `[dlss] ready: in -> out, quality` |
| `--shot-at LIST` | `LARECOMP_SHOT_AT`，整张列表一次启动 | 每帧自己的 `[sb]` 行加 `shots/shotat_NNNN.png` |
| `--dlss-experimental` | `LARECOMP_DLSS_EXPERIMENTAL=1`；加 `--video-ini` 时写 `dlss_experimental = 1`（不请求时写 0） | `[dlss] ... ran at the composite`（真的出了帧）与 `refused (...)` / `did not run (...)`（回落与原因） |
| `--video-ini` | 把 `--hz`、`--upscaler`、`--dlss-experimental` 写进这次运行的临时设置文件，走菜单那条路；不设对应的 `LARECOMP_*` | 与直接设环境变量的运行读同一批日志行；玩家自己的 `larecomp.ini` 不被改动 |
| `--ngx-dir PATH` | `LARECOMP_UPSCALER_DIR` | 只把 `nvngx_dlss.dll` 从该目录拷到这次运行的临时目录（exe 旁边）；驱动自己的 `_nvngx.dll` 不拷，源目录只读 |

`--no-hfr-trace` 不设 `LARECOMP_HFR_TRACE=1`，此时 `[scale-real]` 没有，报告写成警告而不是通过。

三条必须一起读的限制：

1. **没有中间帧。** 这个构建不生成中间帧：世界固定每秒 60 步，帧率行只到 60，显示器再快也只看到游戏自己的 60 帧。
2. **`--upscaler dlss` 要配 `--dlss-experimental` 才可能真的出帧。** DLSS 只在场景合成处跑，那条路径默认关闭；
   只给 `--upscaler dlss` 会得到一行提示并回落。默认构建是回落（`not built`），带 `DLSS_NGX` 编进来的构建在没有
   `nvngx_dlss.dll` 的机器上给出 `sdk-missing`，报告如实写「请求的没生效」，不把回落当成功。判据只认
   `[dlss] ... ran at the composite`：`[scale-real] active=dlss` 是判定，不是画出来的一帧。
3. **`[scale-real]` 的 `in=` 是着色尺寸，不是合成目标尺寸。** 它和 4.2 的 `width=1408 height=792` 是同一类数字，
   都不说明渲染目标本身多大。

`--shot-at` 的列表以前**每次都会缺最后一张**，这是脚本的缺陷，不是游戏的问题：`LARECOMP_SHOT_AT` 本身不结束进程，
脚本用一个更靠后的 `LARECOMP_WINDOW_SHOT` 收尾，而 `device.c` 在 `frame + 1 == WINDOW_SHOT` 的呈现上就退出，写在
同一次迭代后面的 `SHOT_AT` 图像还没落盘。现在收尾帧取 `max(--shot-at, --mid-shot) + 2`，列表里每一帧的图像都能
拿到。两种钩子差一：`SHOT_AT` 判 `frame == N`（直接命名帧号），`WINDOW_SHOT` 判 `frame + 1 == N`。

120 与 160 Hz 的区别只有一处：120 是游戏 60 帧的两倍，每帧一张中间帧；160 是 2 2/3 倍，按 2、3、3 的分数节奏
排，每个图像仍落在自己的刷新上，不排队。两者都不改变世界每秒 60 步。

`tools/test_pc_ingame.py` 用合成日志、合成 PNG 与 argv 覆盖这些解析与判据（`python -B tools/test_pc_ingame.py`），
不启动游戏，也不读游戏文件。

### 4.5 DLSS 的游戏内数字（本检出已重跑）

同一台机器：RTX 5080、Windows、游戏 1.1.0、Vulkan 后端。带 NGX 的构建，`--video-ini` 走菜单那条路（写
`resolution`、`upscaler = dlss`、`dlss_experimental = 1`、`dlss_quality`，不设 `LARECOMP_*`），每轮都留了截图。

| 项目 | 数字 | 读法 |
|---|---|---|
| 渲染 → 输出 | 2560x1440 → 3840x2160 | Resolution = 2160p + DLSS 质量档：4K 输出、1440p 渲染 |
| 帧率 | 4K 下 60.0 fps | 显示器 160 Hz，游戏自己的 60 步/秒 |
| GPU 占用 | 约 25% | 悬浮窗的 GPU 条 |

三条必须一起读的限定：

1. **这是本检出的代码，但仍是实验路径。** 早前集成把 DLSS 的输出 blit 到呈现目标上，绕过了游戏自己的合成，4K
   画面相对室内场景偏白。本检出改成让游戏自己的合成采样 DLSS 的输出（`exec.c` 的 `up_scene_ov_tex`），颜色分级、
   色调映射与抖动照常跑；重跑后发白问题不再出现。看截图核对了走动、物品界面与恢复，角色本身正常；影子闪烁见 4.6 节。
   所以这是实验性结果，不声称发布质量。
2. **输入是真实的画面，运动是估计的。** 颜色与深度来自本帧真实的场景 pass，运动来自 `dlss_motion.c` 的画面估计，
   jitter 恒为 0。快速旋转、细长物体与遮挡边缘会估错，时域累积比完整输入弱。
这组数字证明「这条路径能出帧、能放大到 4K、能稳 60」，不证明画质、不覆盖其它场景、不是发布质量：单场景、单机器。
复测本检出的这一版：

```bash
python -B tools/check_pc_ingame.py --source-root <原始数据树> --output <scratch> \
    --window 3840x2160 --hz 160 --resolution 1x --upscaler dlss \
    --dlss-experimental --ngx-dir <放着 nvngx_dlss.dll 的目录> \
    --shot-at 3600,3850,4350,4550 --mid-shot 3665 \
    --input "3650:STICK_RIGHT:35,3900:PLUS:6,4200:B:6,4400:STICK_LEFT:40"
```

`--ngx-dir` 只读；脚本把 `nvngx_dlss.dll` 这一个 NVIDIA 签名的发行文件拷进这次运行的临时目录，驱动自己的
`_nvngx.dll` 留在驱动装的位置。仓库和构建产物里都没有 NVIDIA 文件。

### 4.6 菜单入口与影子闪烁（本检出）

**入口**：Windows 上的 EoW 在**设置 → 画面 → 实验性**里有两行。画面页就是 Video 页，`runtime/ui/menu.mm` 里它的标签
ID 是 0；通用页 General 的 ID 是 11，那一页没有这两行。这两行由画面页的 `tab_display` 画出，通用页的 `general_draw`
没有它们。早前自动化截图只把键盘焦点停在 General 上，旧稿因此把位置写成了「通用」，是错的：

| 行 | 取值 | 设置键 | 何时生效 |
|---|---|---|---|
| DLSS（实验性） | 关 / 开 | `dlss_experimental = 0 / 1` | 重启游戏 |
| DLSS quality | Auto / DLAA / 质量 / 均衡 / 性能 / 极致性能 | `dlss_quality = 0..5` | 立即 |

DLSS 那一行只是允许渲染器提交，还要在 Upscaler 行选 DLSS、Resolution 选输出尺寸（渲染尺寸由 DLSS 档位换算），
并且用 `DLSS_NGX=<SDK include>` 编出来的构建加玩家自己放好的 `nvngx_dlss.dll`。缺一样时 Upscaler 行下方与 DLSS
这一行下方都会显示实际跑的模式和原因。环境变量 `LARECOMP_DLSS_EXPERIMENTAL` 仍然优先，只对本次运行有效；
`--video-ini` 走的是菜单那条路，写临时设置文件。

**画面（历史记录）**：早前的高刷新运行里出现过**影子闪烁**——高刷新下墙上的影子和地板交替明暗。根因是中间帧的
重放从 CPU 字节读 uniform，而录制帧绑的是 GPU 上 dispatch 结果的副本。中间帧机制已整块删除，这条现象不可能再出现；
`gwc` 的 GPU 副本现在对所有 stage 一律生效。

**修正后的核对**：4.5 节那两轮 `--video-ini` 的 4K DLSS 运行（120 与 160 Hz，各 4700 帧、各带截图）在核对的截图里
**没有再看到墙与地板交替明暗**。**只看了首个房间**，其它房间、全屏特效与硬切没有逐个看，所以这里不写「影子问题
已解决」，只写「这一版的默认取值在首个房间里让交替明暗不再出现」。

### 4.7 原生 90 / 120 FPS 实测（Windows，游戏 1.1.0）

2026-12-18 在 RTX 5080、Vulkan、1280×720 窗口和 720p 档下测试。每档使用独立空存档，
通过临时 ini 设置 `fps_cap`。在首个可操作房间中，按目标帧率换算输入帧数，
用 `LARECOMP_INPUT` 向右推摇杆半秒，松开后等角色停稳。三次运行均正常退出。

| 目标 FPS | 右移输入 | 稳定段游戏更新次数/秒 | 移动中坐标变化次数/秒 | 横向位移（游戏单位） | Vulkan 连续帧号数 |
|---:|---|---:|---:|---:|---:|
| 60 | `3480:STICK_RIGHT:30` | 59.93 | 59.90 | 2.66685 | 3660 |
| 90 | `5220:STICK_RIGHT:45` | 89.87 | 90.03 | 2.66728 | 5490 |
| 120 | `6960:STICK_RIGHT:60` | 119.83 | 120.02 | 2.66664 | 7320 |

从测试进程只读采样游戏的帧计数器、时间步长和角色横坐标。稳定段取退出前 28 秒至退出前 5 秒，
用计数器增量除以实时时长。移动时约每毫秒采一次横坐标，以第一次到最后一次变化之间的间隔估算
位置更新频率。位移包括松开后的减速过程。三档最高速度均为 5.2，位移差异小于 0.1%。
用 `LARECOMP_SB_TRACE=1` 的帧号检查提交连续性。清晰度、菜单和不同关卡的负载会影响实际帧率。
这组结果只覆盖上述场景，未测显示器实际扫描输出、其他游戏版本或所有物理对象。

## 5 构建与旁证

无数据构建已通过，`make -j4 GEN=generated-eow` 产出 `build/eowrecomp.exe`，只有 3 条 unused variable 编译警告，`--help` 退出码 0 且无警告。上游 `tools/test_dynres.py` 以 `CC="clang -include runtime/platform/win_compat.h"` 运行得到 87/87。

带 NGX 的构建（DLSS 真绑定）也在本机通过，头文件只读、不进仓库、产物里没有一个 NVIDIA 文件：

```bash
D:/DevEnv/msys64/usr/bin/bash.exe -c 'export PATH=/ucrt64/bin:/usr/bin:/bin; \
  make -j8 DLSS_NGX=<NGX SDK 的 include 目录> build/eowrecomp.exe'
# build/eowrecomp.exe（本检出实测 32,393,728 字节），3 条 unused-but-set 警告，--help 退出码 0
```

`--help` 要能看到 MSYS2 UCRT64 的 `bin`（SDL3 与其余 DLL 在那里）；PATH 里没有它时进程直接以 `0xC0000135`
（DLL 未找到）退出，这是环境问题，不是构建失败。

`dlss_ngx.cpp` 被编译两次：MinGW 目标编其余逻辑，`--target=x86_64-pc-windows-msvc` 编一层纯 C 参数桥
（`eow_ngx_set_*` / `eow_ngx_get_*`）。原因是 `NVSDK_NGX_Parameter` 的 MSVC vtable 槽位顺序与 Itanium 不同，从
MinGW 一侧直接调 vtable 会落到错的重载上（`dlss_ngx.cpp` 顶部的实测表：MinGW 的 `Set(ull)` 落到 MSVC 的
`Set(void*)`）。两个目标链接进同一个 exe。桥本身的正确性由此保证；DLSS 在游戏里是否跑起来由 4.5 节的运行回答。

带数据构建也在本机完成：`make gen GEN=generated-eow` 之后 `make -j4 GEN=generated-eow` 链接出 `build/eowgame.dll`，运行时与 1.1.0 的 build ID 匹配并成功加载（4.2 节就是用它跑的）。前提是 LF 行尾：CRLF 检出让 `GAMELIB_ID`（`Makefile` 对生成器与头文件算出的哈希）与库的 `.id` 不符，运行时拒绝加载；这是检出问题，所以没有用任何覆盖开关绕过。

可选测试 `tools/test_vk_pipelines.sh` 本轮在本机实跑通过（只跑 `256 1` 一组，未跑默认值与扩展组）：

```bash
D:/DevEnv/msys64/usr/bin/bash.exe -lc 'export PATH=/ucrt64/bin:/usr/bin:/bin; bash tools/test_vk_pipelines.sh 256 1'
# device: NVIDIA GeForce RTX 5080
# 71 graphics pairs, 45 compute programs, 140 skipped, 0 failures, 0 validation messages
```

`VK_LOADER_DEBUG=layer` 下可以看到这个测试进程实际插入的校验层是
`VK_LAYER_KHRONOS_validation`（`D:\DevEnv\msys64\ucrt64\bin\VkLayer_khronos_validation.dll`，MSYS2
`vulkan-validation-layers 1.4.363.0`，即脚本里 `VK_ADD_LAYER_PATH` 指向的 `/ucrt64/bin`；机器上另装了 Khronos
SDK 1.4.341.1，但本次生效的不是它）。同一份输出里还列出隐式层 `VK_LAYER_GAMEPP`、`VK_LAYER_NV_present`、
`VK_LAYER_NV_optimus`，它们由驱动与第三方 SDK 隐式加载。140 个跳过是测试自身的取舍（模糊输入翻译失败，见
`tools/test_vk_pipelines.c` 的 `n_skip`），不是失败。这一项不属于上面十一步，跑它需要 GPU 与 shaderc；它证明的是
合成着色器能建成真实管线，不是游戏在 Vulkan 上画面正确——跑它的时候游戏本身没有被运行（4.2 节那次运行是另一件事）。

## 6 带数据验收

上游只接受玩家自行提取的 exefs 与 romfs，放在本地 `extracted/` 目录，不接受 NSZ 或其它打包格式的直接输入，也不提供获取方式。先 `make gen GEN=generated-eow` 生成 C，再 `make -j4 GEN=generated-eow` 链接出 `build/eowgame.dll`。

1.1.0 为主目标，1.0.0 只作回归。两版各自使用独立 `--data-dir`，存档与缓存不跨版本混用，回滚时同时换回旧版本、旧 `eowgame.dll` 与旧数据目录。不对存档兼容性做任何假设。`ASPECT_SITE_21..25` 取值为 0 的地址被有意跳过，不构成启动阻塞。渲染正确性以多驱动一致性与人工场景核对为准，不要求 Metal 对照。

## 7 验收矩阵

分辨率取 1080p、1440p、4K、8K，刷新率取 60、120、144、160、165、240，按显示器实际可用模式取舍。16:9 下 4x 档名义为 7680x4320，这是 `output_scale.c` 按 1080/792 修正后的 3D 目标，不是面板分辨率。

每一格必须分别记录四个量，不得合并成一个数字。

| 量 | 说明 |
|---|---|
| 内部 3D 尺寸 | 游戏实际绘制的像素 |
| 重建帧数 | 每源帧插入的中间帧数，0 表示关闭 |
| swapchain 提交 | 每秒呈现次数 |
| 物理模式 | 面板刷新率，由 OS 模式决定 |

正常条件下世界逻辑为 60 步每秒。**这个构建不生成中间帧**，所以 240 Hz 显示器上看到的仍是游戏自己的 60 帧。物理 8K240 在本机未测。

## 8 帧时间口径

1. 先剔除进入场景前 120 帧，着色器编译与资源上传单独记录。
2. 每场景采样至少 3 段，每段不少于 60 秒，取相邻两次呈现的间隔。
3. 报告 P99 帧时间与最慢 1% 间隔均值的倒数，两者分别给出并注明所用口径。
4. 240 Hz 的单帧预算为 4.167 ms，这是呈现目标而非逻辑目标。
5. 同时写明 GPU 型号与驱动版本，API 版本不能替代驱动版本。

## 9 通过门槛

| 项目 | 判据 |
|---|---|
| 启动 | 1.1.0 通过版本门，无补丁断言失败，日志无 `main+0x` 崩溃行（本机已在 4.2 节的场景上通过） |
| 画面 | 场景截图逐项归因，保留的差异必须写明来源 |
| 帧时间 | 稳态 P99 与 1% low 均达标，且注明采样口径 |
| 游戏速度 | 世界步与音频不因超分改变 |
| 输入延迟 | 同一按键在 60、120、240 Hz 下的呈现时间差给出数值，240 Hz 不得比 120 Hz 差 |
| 音频同步 | 连续 10 分钟漂移小于一帧每分钟，无周期性爆音 |
| 内存 | 1080p 到 8K 三档峰值给出，8K 不触发驱动降级或崩溃 |
| 硬切 | 镜头硬切与关卡切换允许一帧重置，不得持续拖影 |
| 遮挡与特效 | 烟雾、火焰、水面、后处理逐项与参考画面一致 |
| HUD | 先与 3D 场景分离再做时域超分，HUD 与菜单按原生分辨率叠加，不被放大 |
| 超分归因 | 日志的 `[upscaler] requested ... active ... reason ...` 与实际画面一致，菜单状态行与日志同名 |
| DLSS 输入 | 运动矢量是引擎运动而不是画面估计；jitter 真的加在场景投影上（本检出两者都不满足，只作为未达成项列出） |
| DLSS 画面 | 带 `DLSS_NGX` 构建加 `--dlss-experimental --ngx-dir`，游戏内至少一个场景出帧（`[dlss] ... ran at the composite`）且画面无拖影、无闪烁、颜色与不开超分时一致。本检出已重跑 1080p→4K：源合成成功、发白已修正，首个房间的截图里没有墙与地板交替明暗（4.6 节），**其它场景未核对，未通过** |
| 边界识别 | 日志与边界状态机的结论一致：每一帧都确认到合成，HUD 不被当成场景，暂停背景不被当成合成（4.2 节在一个场景上通过，其它场景与特效待补） |
| 回退 | 关闭超分后画面回到基线，换版本加换数据目录可回滚 |

干净的构建或安静的日志不算通过，只有看到它工作才算通过。

## 10 发布阻塞项

1. 带本地数据完成 1.1.0 首次进游戏——**已在本机完成**：1.1.0 通过版本门，日志无补丁断言失败、无崩溃行，
   首个房间可走动（4.2 节）。其它房间与全部特效仍未逐个核对。
2. 在 1080p 与 4K 上建立 P99 与 1% low 基线，并给出驱动版本。
3. 核对 4x 档实际输出尺寸，记录 16384 纹理上限带来的裁剪比例（裁剪现在会写日志，比例仍要人工核对）。
4. 场景/HUD 边界状态机的游戏内验证**已在一个场景上完成**：首个房间、走动与开合物品界面共 4700 帧，每帧都有
   `[sb]` 行，暂停背景没有被当成合成（4.2 节）。仍未验证的是其它房间、全屏特效（烟雾、火焰、水面、后处理）与
   硬切，这些要按同一方法逐项补。
5. 验证 HUD 与场景分离后再做超分与叠加的完整链路。
6. 完成回滚演练，确认存档与缓存不跨版本。
7. 可选测试 `tools/test_vk_pipelines.sh` 的 UBO 绑定判定缺口（曾经把 GMap 的 binding 20 判成未知）在本检出的
   `tools/test_vk_pipelines.c` 里已不再是问题，本机 `256 1` 实跑为 0 失败；默认规模与扩展规模仍未跑，真实管线的
   覆盖范围也还没和游戏里的 GMap 用法逐一对照。
8. 超分按 [pc-upscaling-zh.md](pc-upscaling-zh.md) 的里程碑推进（M0、M1 已完成；M2 只有两个离线检查器
   ——`tools/pc_motion.py` 与 `tools/pc_frame.py`——就绪，运行时导出端未开始，还没有任何真实样本被核对），在此之前
   不给 240 Hz 任何承诺。
9. DLSS 仍是实验路径。本检出已在 RTX 5080 上用 `--video-ini` 重跑 1920x1080 → 3840x2160，4K 120/160 Hz 两轮各
   4700 帧、各 4316 次源合成成功（4.5 节），颜色分级改由游戏合成完成后发白问题不再出现。首个房间的截图里没有墙与
   地板交替明暗（4.6 节），其它场景未核对。未达成的仍是画质与输入：运动矢量是画面估计（`dlss_motion.c`）、jitter 恒为 0、
   DLAA 仍被拒绝。所以不对外说「本检出已支持 DLSS」，也不把这组数字当发布质量。
10. DLSS 的复测已按 4.5 节的命令在本检出上完成（`[dlss] ... ran at the composite` 出现，4K 不再发白，120 / 160 Hz
    的 `mid` 条数为 700 / 1167，两轮各 4316 次源合成）。剩余项是其它场景的墙与地板交替明暗核对（只核对了首个房间）、
    其它场景的画质核对，以及 `dlss_motion.c` 的估计误差。
