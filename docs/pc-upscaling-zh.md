# Windows x64 Vulkan 超分与放大（EoW / ReTri）

## 现状与本文边界

本检出的 Windows/Vulkan 后端**已经画出来的**放大仍然只有两级：双线性，以及 `UPSCALE_FSR1`（空间域 EASU + RCAS，
`runtime/settings.h` 的 `UPSCALE_*` 与 `runtime/nvn/vulkan/exec.c` 的 `post_process()`）。

基础设施轮交付的是**契约、判定、探测、观测和一个离线比对器**，不是新的画面。本检出在此之上把 NGX/DLSS 绑定真的
编译了进来，并加了一条默认关闭的实验路径。

DLSS 已经在游戏里跑出过帧，而且**本检出的这一版也重跑过**：RTX 5080 / Windows 上用 `--video-ini` 实测了 1920x1080
到 3840x2160 的 DLSS（1x 内部尺寸、4K 输出，120 / 160 Hz 目标），两轮各 4700 帧、各 4316 次源合成成功，稳定游玩段
有 700 个输入帧与 700 / 1167 个中间帧，暂停物品界面已排除在统计外（见「本机实测」）。本检出改了那条路径的两处：
颜色分级改由游戏自己的合成完成，DLSS 的输出作为**合成的输入**而不是拷到目标上；重跑后早前偏白的问题不再出现。
早前报的**影子闪烁**在首个房间的截图里不再出现（见「本机实测」里的明暗交替与 `LARECOMP_VK_GW_COPY` 的对照）。
所以本文的分工是：本检出 = 代码与游戏内运行都是这一版，结论只到实验路径，不是发布质量。全文标注要分清：

- **真实 GPU**：本机执行并回读字节，对象是离屏图像。
- **游戏内实测**：本机运行游戏，日志与截图对照；单场景单次观察，不是基线。
- **OS 枚举**：操作系统报告的模式表，非本机测量。
- **模拟**：纯算术、模拟帧或离线文档比对，未接触 GPU、窗口、游戏。
- **未测**：本检出没有任何运行证据。

「已实现」只描述本检出里能读到的代码行为。游戏内的证据有两种，都来自本机跑游戏，但都不是离屏回读也不是模拟：
帧率是单次观察；场景/HUD 边界状态机是一条脚本化运行里逐帧日志与截图的对照（见「本机实测」）。前者不构成基线，
后者只覆盖一个场景，两者都不构成普遍结论。DLSS 的游戏内数字来自本检出的重跑，标签是「游戏内实测」，但只覆盖
首个房间这一个场景，仍是实验路径，不能当发布质量。

构建、启动与基线验收见 [pc-recomp-zh.md](pc-recomp-zh.md)，逐项验收矩阵见
[pc-acceptance-zh.md](pc-acceptance-zh.md)，Vulkan 逐 GPU 默认值见
[vulkan-gpu-defaults.md](vulkan-gpu-defaults.md)。

## 本轮交付

| 交付物 | 位置 | 性质 |
|---|---|---|
| 超分契约与纯判定引擎 | `runtime/nvn/vulkan/upscaler.h`、`upscaler_decide.c` | 已实现，含单元测试 `tools/test_upscaler_decide.py` |
| 能力探测 | `runtime/nvn/vulkan/upscale_probe.c` | 已实现，含单元测试 `tools/test_upscale_probe.py` |
| 设置项与覆盖开关 | `runtime/settings.c/.h`、`runtime/ui/menu.mm` | 已实现，含单元测试 `tools/test_settings.py` |
| 场景/HUD 显式边界 | `runtime/nvn/vulkan/scene_boundary.h/.c` | 已实现，含单元测试 `tools/test_scene_boundary.py`；观测开关 `LARECOMP_SB_TRACE=1` 已在游戏内跑过一个场景 |
| 运动矢量离线比对 | `tools/pc_motion.py` | 已实现，含单元测试 `tools/test_pc_motion.py`；只判手写或离线导出的文档 |
| 帧元数据离线比对 | `tools/pc_frame.py` | 已实现，含单元测试 `tools/test_pc_frame.py`；只判手写或离线导出的文档 |
| 探测调用、两个 NVIDIA 设备扩展、两个空的 present 钩子位 | `runtime/nvn/vulkan/device.c` | 已实现：探测只写日志；扩展在探测到运行时或实验开关时请求；present 钩子仍为空 |
| 判定日志与边界观测接入 | `runtime/nvn/vulkan/exec.c` | 已实现：默认路径只读不写；实验开关打开时在合成处接管一帧（`up_composite_dlss`） |
| `output_scale.c` 两处真实缺陷 | `runtime/nvn/output_scale.c` | 已修复，含 `tools/test_output_scale_8k.py` |
| NGX/DLSS 绑定（C ABI + 真绑定 + 回落） | `runtime/nvn/vulkan/dlss_ngx.h`、`dlss_ngx.cpp` | 已实现；默认构建编译回落分支，`DLSS_NGX=<SDK include>` 时编译真绑定。本检出用带 NGX 的构建在游戏里跑出 1080p→4K 的源合成（RTX 5080，120 / 160 Hz 两轮各 4316 次，见「本机实测」）；实验路径 |
| 实验性合成时超分路径 | `runtime/nvn/vulkan/exec.c`（`up_composite_dlss`）、`dlss_motion.c` | 已实现，默认关闭（菜单的「DLSS（实验性）」或 `LARECOMP_DLSS_EXPERIMENTAL=1` 才进）；运动矢量是画面估计，不是游戏引擎的；输出交给游戏合成采样，不再直接 blit 到目标 |
| 直接 NGX 的两个设备扩展 | `runtime/nvn/vulkan/device.c` | 已实现：有实验开关或 Streamline 运行时且驱动同时提供两个 `VK_NVX_*` 时才请求，缺一个就只打日志 |

设置里可选 `native`、`bilinear`、`metalfx`（macOS 的 MetalFX，Windows 上映射到 FSR 1）、`fsr1`、`fsr-temporal`、
`dlss`、`dlaa`，另有 `LARECOMP_UPSCALER` 环境变量覆盖本次运行的取值（不写入 `larecomp.ini`，玩家在菜单里选一次
即结束覆盖）。当实际运行的模式与请求的不同时，菜单的 Upscaler 行下方显示运行中的模式和原因。

Windows 上 EoW 的高刷新与 DLSS 是菜单里的两行，见下一节。

## Windows 的开关：设置 → 画面 → 实验性

入口是**设置 → 画面 → 实验性**一节（画面页就是 Video 页，`runtime/ui/menu.mm` 里它的标签 ID 是 0；通用页 General 的
ID 是 11，那一页没有这两行），Windows 的 EoW 才有这两行，行名的中文来自 `runtime/ui/lang/zh-Hans.inc`。这两行由
画面页的 `tab_display` 画出、通用页的 `general_draw` 没有它们。早前自动化截图只把键盘焦点停在 General 上，所以旧稿
把位置写成了「通用」：

| 行 | 取值 | 写进 `larecomp.ini` |
|---|---|---|
| DLSS（实验性）（DLSS (experimental)） | 关 / 开 | `dlss_experimental = 0 / 1` |

- **DLSS 要重启**：这个开关在创建设备时读一次（`device.c` `vk_dlss_experimental_freeze`），改完退出重开才生效。
- **只打开这一行不够**：上面的 Upscaler 行要选 DLSS，输出尺寸由 Resolution 行决定（2160p 就是 4K 输出，
  渲染尺寸由 DLSS 档位换算：Quality 画 2/3、Balanced 0.58、Performance 1/2、Ultra 1/3、DLAA 画满），
  并且用 `DLSS_NGX=<SDK include>` 编出来的构建加玩家自己放好的 NVIDIA 签名运行时（`nvngx_dlss.dll`）。
  缺一样时 Upscaler 行下方与 DLSS 这一行下方都会显示实际跑的模式和原因，不会假装成功。
- **环境变量仍然优先，且只对本次运行有效**：`LARECOMP_DLSS_EXPERIMENTAL` 盖过 DLSS 那一行，不写回文件。
- **复测走菜单这条路**：`tools/check_pc_ingame.py --video-ini` 把 `--upscaler`、`--dlss-experimental` 与
  `--hz`（写 `fps_cap`）放进临时设置文件，而不是设 `LARECOMP_*`；玩家自己的 `larecomp.ini` 不被改动。

## 把 DLSS 编进来（DLSS_NGX，MS ABI）

默认构建**不含任何 NVIDIA 文件**，`dlss_ngx.cpp` 编译回落分支，状态行是 `not built`。要编进真绑定，把一份 NGX SDK
的头文件目录指给 make（只读头文件，不链接 SDK 的静态库）：

```bash
make -j8 DLSS_NGX=<NGX SDK 的 include 目录> build/eowrecomp.exe
```

- **只读头文件。** SDK 的静态库是 MSVC 产物，MSYS2 的 clang/lld 链接不了，所以绑定在运行时从 `_nvngx.dll` /
  `nvngx.dll`（核心）与 `nvngx_dlss.dll`（技术）里解析导出地址；构建产物里没有一个 NVIDIA 文件，头文件也不进仓库。
- **MS ABI 的第二遍编译。** `NVSDK_NGX_Parameter` 是 MSVC 的 C++ 接口，MSVC 与 Itanium 的 vtable 槽位顺序不同
  （`dlss_ngx.cpp` 顶部有实测表：MinGW 的 `Set(ull)` 会落到 MSVC 的 `Set(void*)`）。所以同一个源文件被编译两次：
  MinGW 目标编译其余全部逻辑，`--target=x86_64-pc-windows-msvc`（`NGX_MSABI_TARGET` 可覆盖，aarch64 走
  `aarch64-pc-windows-msvc`）编译一层纯 C 的参数桥 `eow_ngx_set_*` / `eow_ngx_get_*`，两个目标链接进同一个 exe。
- **参数只走桥。** 任何 vtable 调用都不许从 MinGW 那一半发出，桥里按 SDK 自己的声明选重载，所以 SDK 改声明时是
  编译错误，而不是运行时的错槽调用。
- **运行时去哪找模块。** 先 exe 旁边，再 `LARECOMP_UPSCALER_DIR`，核心还可以从驱动注册表记录的 NGX 安装目录加载；
  不走 PATH，避免捡到别的安装留下的副本。
- 本机用一份 NGX 头文件目录跑通了 `make -j8 DLSS_NGX=... build/eowrecomp.exe`，产出 `build/eowrecomp.exe`（32,393,728
  字节），只有 3 条无关的 unused 警告，`--help` 退出码 0。这个构建随后在游戏里跑出了 4K 源合成（见「本机实测」）；
  构建本身仍只证明它能编译和链接，画质结论只到那一次运行。
- **模块来源要可信。** 绑定只按名字在 exe 旁边和 `LARECOMP_UPSCALER_DIR` 里找，不走 PATH；`nvngx_dlss.dll` 是 NVIDIA
  签名的发行文件，由玩家自己放进那个目录，仓库与构建产物里都没有它。复测脚本暂存它时也只拷这一个文件。

## 实验路径与环境变量

合成时超分（在场景合成之后、HUD 之前）是一条**默认关闭**的实验路径，`exec.c` 的 `up_composite_dlss`：

```
场景颜色（本帧、HUD 之前）+ 本帧场景深度 + 估计运动 -> eow_dlss_evaluate -> 输出尺寸图像
    -> 作为这一笔合成的采样源（up_scene_ov_tex）-> 游戏自己的合成做颜色分级 -> HUD 叠加
```

最后一步是本检出与早前集成的差别：早前是把 SDK 的输出 blit 到呈现目标上，那条路径跳过了游戏自己的颜色分级，
4K 画面相对室内场景发白；现在输出只在合成里替换被采样的场景纹理，分级、色调映射与抖动仍由游戏跑。

| 变量 | 作用 |
|---|---|
| `LARECOMP_DLSS_EXPERIMENTAL=1` | 打开合成时超分路径，并让设备请求两个 `VK_NVX_*` 扩展；不开就什么都不变。设了它就盖过菜单的 DLSS 行 |
| `LARECOMP_UPSCALER` | 本次运行请求的模式（`dlss`、`dlaa`、`fsr1`…），不写回 `larecomp.ini` |
| `LARECOMP_UPSCALER_DIR=<dir>` | NGX 模块的第二个查找目录（exe 旁边优先）；复测脚本也从这里取要暂存的模块 |
| `LARECOMP_SB_TRACE=1` / `LARECOMP_HFR_TRACE=1` | 每帧一行 `[sb]` / `[scale-real]`，读边界与每帧真实的缩放 |

环境变量只在这次进程里有效，且优先于菜单：两个开关都先读环境变量，没设时才看 `larecomp.ini` 里菜单写的值。
菜单是玩家用的那条路，环境变量是复测用的。

复测脚本把上面两个 DLSS 开关包成命令行参数，一次运行就能把模块放到 exe 旁边：

```bash
python -B tools/check_pc_ingame.py --source-root <原始数据树> --output <scratch> \
    --window 3840x2160 --hz 60 --resolution 2160p --dlss-quality 2 --upscaler dlss \
    --dlss-experimental --ngx-dir <放着 nvngx_dlss.dll 的目录> \
    --shot-at 3600,3850,4350,4550
```

- `--dlss-experimental` 设 `LARECOMP_DLSS_EXPERIMENTAL=1`；没有它，`--upscaler dlss` 只会得到一行提示加回落。
- `--video-ini` 改走菜单那条路：`--hz`（写 `fps_cap`）、`--upscaler`、`--dlss-experimental` 写进这次运行的临时设置文件
  （`fps_cap`、`upscaler`、`dlss_experimental`），不再设 `LARECOMP_DLSS_EXPERIMENTAL`。想复测玩家实际会点的开关时用它。
- `--ngx-dir` 设 `LARECOMP_UPSCALER_DIR`，并**只**把 `nvngx_dlss.dll` 拷进这次运行的临时目录（exe 旁边）。
  驱动自己的 `_nvngx.dll` 留在驱动装的位置，其余文件一律不拷，源目录只读。这个模块是 NVIDIA 签名的发行文件，
  由玩家自己放到那个目录，仓库里没有它，也不随包。
- 判据只认 `[dlss] ... ran at the composite` 这类日志行：`[scale-real] active=dlss` 是判定，不是画出来的一帧。
  没有该行时脚本报原因（`no-motion`、`sdk-missing`、`failed: ...`），不把回落算通过。

四条必须一起读的限制：

1. **运动矢量是画面估计，不是引擎运动。** `dlss_motion.c` 用本帧与上一帧场景亮度做三层块匹配（1/4、1/8、1/16），
   输出渲染分辨率的 RG16F，方向是 `prev - current`。快速旋转、细长物体、遮挡边缘会估错；它不读游戏的相机或顶点。
2. **jitter 恒为 0。** 亚像素相位要加在游戏的场景投影上（那是 `runtime/gen` 的补丁），本检出没有改，所以 SDK 没有
   可用的亚像素信息，时域累积比应有的弱。这是本轮的限制，不粉饰。
3. **游戏内证据属于本检出。** 本检出的这一版在 RTX 5080 上重跑了 1920x1080 → 3840x2160 的 DLSS，两轮各 4316 次
   源合成成功并记到了中间帧数（见「本机实测」）。颜色分级改由游戏合成完成之后，早前偏白的问题不再出现；影子闪烁
   在首个房间的截图里不再出现，其它场景未核对。这是实验路径的结果，不声称发布质量。
4. **DLAA 实际上跑不了。** 判定要求 DLAA 的输出等于渲染尺寸（放大尺寸请求报 `extents-not-native`），而绑定
   `eow_dlss_evaluate` 只接受放大（非放大报 `extents-not-upscaling`）。两条规则今天互相排除，所以 DLAA 在原生尺寸
   也到不了 SDK。这是本检出的已知缺口，不写成「已支持」。

## 帧率与 `--shot-at`

帧率只有一个来源：设置 → 画面 → 帧率（`fps_cap`）。世界固定每秒 60 步，所以菜单只给 30（游戏自己的 30 fps 模式）、
45（跑不满 60 的机器）和 60（游戏自己的速率）；**这个构建不生成中间帧**，没有任何高于 60 的档位。

`tools/check_pc_ingame.py` 的 `--shot-at` 列表以前**每次都会缺最后一张**：`LARECOMP_SHOT_AT` 本身不结束进程，脚本
用一个更靠后的 `LARECOMP_WINDOW_SHOT` 收尾，而 `device.c` 在 `frame + 1 == WINDOW_SHOT` 的呈现上就退出，写在同一次
迭代后面的 `SHOT_AT` 图像还没落盘。现在收尾帧取 `max(--shot-at) + 2`，列表里每一帧的图像都能拿到。
`SHOT_AT` 判的是 `frame == N`（直接命名帧号），`WINDOW_SHOT` 判的是 `frame + 1 == N`，两者差一，写脚本时不要混。

## 本轮未交付

- **DLSS 仍是实验路径，不算交付。** 真绑定能编译、能链接，合成时路径在 RTX 5080 上跑出了 1080p→4K 的源合成
  （120/160 Hz 两轮各 4316 次，见「本机实测」），发白问题已随颜色分级改由游戏合成而消失；影子闪烁在首个房间里
  未再出现（见「本机实测」的明暗交替一节），其它场景未核对。默认构建仍是回落（`not built`），
  默认路径仍是 FSR 1。
- **运动矢量是估计值，不是引擎运动。** 游戏 NVN 命令流仍没有可用的运动矢量来源；实验路径用 `dlss_motion.c` 从画面
  估计，快速旋转与遮挡边缘会错。`tools/pc_motion.py` / `pc_frame.py` 仍只是判据，不产生矢量、不导出帧。
- **没有随包任何 SDK 文件。** 不随包 Streamline，也不随包 FidelityFX；NGX 只读头文件编译，模块在运行时由玩家机器
  上的驱动提供。`upscale_probe.c` 仍只检查文件在不在、能不能加载。
- **没有亚像素 jitter。** 场景投影没改，`jitter_x/y` 恒为 0。
- **没有中间帧。** 这个构建不生成中间帧：画面只有游戏自己的 60 帧，帧率行只到 60。实验开关的这一版已在游戏里跑过
  （见「本机实测」），结论只到实验路径。
- **8K240 从未在物理显示器上出现过。** 本机显示器报告 3840x2160@160，没有任何 8K 或 240 Hz 模式；8K 只验证到离屏
  分配，240 Hz 只验证到调度模型。

## 一帧里能插的地方

呈现链是确定的：

1. `device.c` `backend_present_now()`：`vk_frame_begin()` 取到窗口图像，`output_scale()`（`output_scale.c`）算出
   缩放系数和窗口矩形 `vx/vy/vw/vh`。
2. `device.c` 调用 `vk_present_draw(cb, b, vx, vy, vw, vh, pv)`。
3. `exec.c` `vk_present_draw()` 先算内容占比
   `fx = b->scalable && b->ax > 0 ? b->sx / b->ax : 1`（动态分辨率下内容只占纹理左上角），
   再调 `post_process()`：SMAA → FSR1 EASU → RCAS，最后用 present 管线画进窗口。
4. `device.c` 的 `menu_render()` 在放大之后绘制。

第 4 步容易被误读，这里说清楚：**`menu_render()` 只画 ReTri 自己的覆盖层**（ImGui 的帧率、运行计时、卡片和菜单），
它按窗口分辨率绘制，和游戏内容无关。**它不画游戏内 HUD。** 游戏内 HUD 由游戏自己的 draw 画进那张游戏图像里，
因此天然会被一起放大。

所以「UI 在放大之后以原生分辨率重绘」这件事**不可能靠 `menu_render()` 得到**。要做到它，必须在游戏自己的帧里切出
一个显式分界点：

```
场景合成完成（HUD 之前） → 时域超分到输出尺寸 → 游戏 HUD 在输出尺寸上叠加
```

这条分界点在 guest 的帧内部，不在 present 阶段。也就是说，`post_process()` 那个位置适合空间放大（FSR1 已在那里，
行为正确），而时域超分需要更早的入口。

## 场景合成与 HUD 的边界

`exec.c` 的 `draw_` 用一条启发式判断「这一笔是把场景图合成进目标」：`mirror_scene_size()`（`runtime/hle/mirror.c`）
比较采样纹理与目标图像的宽高——不超过目标宽、至少一半宽、高度不超过目标、宽高比误差在 1% 内；同时要求这一笔是
无混合的全屏 draw、视口覆盖整个目标、采样的是被呈现的纹理。它最初是为镜像模式找「世界」用的。

**它单独不够用。** 暂停界面的 192×108 模糊背景、动态分辨率下的非整尺寸目标、无混合的全屏特效都会命中或错过；
镜像模式本身还会改变 `flip_x`。把它当作唯一判据，失败的表现是把 HUD 当场景喂进超分。

跨帧的 draw 配对（蒙皮、实例化、顶点缓冲复用都会让不同物体共用同一个 key）结果不可靠，不能拿来当「这一笔是 HUD」
或「这一笔和上一帧是同一个物体」的证据。

所以本轮把边界做成**显式状态机**，`runtime/nvn/vulkan/scene_boundary.h/.c`：

| 调用 | 时机 | 作用 |
|---|---|---|
| `sb_begin_frame(frame)` | 每帧一次，在帧内第一笔 draw 之前 | 开始这一帧；重复调用会清空前一帧学到的东西 |
| `sb_note_draw(...)` | 每笔 draw | 记录目标、目标尺寸、采样纹理及其尺寸、是否全屏、是否采样被呈现纹理、是否混合 |
| `sb_note_frame_inputs(...)` | 每帧一次 | 记录颜色、深度、运动各自的帧号和可信性 |
| `sb_scene_composite_confirmed()` / `sb_composite()` | 帧内任意时刻 | 这一帧是否确认了合成，以及合成的是哪张纹理、什么尺寸 |
| `sb_hud_started()` | 帧内任意时刻 | 合成之后第一笔画进同一目标的 draw 是否已经发生 |
| `sb_frame_valid_for_temporal()` | 帧内任意时刻 | 这一帧的数据是否可用于时域超分 |
| `sb_reset()` | 尺寸、渲染比例或模式变化时 | 全部遗忘 |

规则：

- 合成是**一笔**全屏、无混合、采样被呈现纹理、尺寸符合场景规则的 draw；尺寸规则 `sb_scene_size()` 与
  `mirror_scene_size()` 相同，放在一起以免两处漂移。
- 合成之后第一笔画进同一目标的 draw 就是 HUD；此后本帧不再确认第二次合成（HUD 之后的全屏特效不是场景）。
- 没有确认合成的帧永远不能用于时域；每个事实都带帧号，别的帧的事实算过期。
- 状态只有一份，只由渲染线程读写，不加锁、不分配、不碰 Vulkan。

**接入方式默认只观测。** `exec.c` 的 `draw()` 在帧内第一笔 draw 前调 `sb_begin_frame()` 并 `sb_note_frame_inputs()`，
每笔 `draw_()` 调 `sb_note_draw()`；本帧没有引擎运动矢量、深度也无法证明同帧，所以两个可信位都传 false。默认路径下
这些状态只影响判定日志（`[upscaler] ... scene only|HUD included`），不改画出来的东西；只有菜单的「DLSS（实验性）」
（或 `LARECOMP_DLSS_EXPERIMENTAL=1`）打开时 `up_composite_dlss` 才真的在合成处接管一帧。

**这套状态机已经在一个场景上对着画面验证过**（首个房间、走动、开合物品界面，4700 帧，见本文「本机实测」与
[pc-acceptance-zh.md](pc-acceptance-zh.md) 的 4.2 节）：每帧一行 `[sb]`，走动帧 `confirmed=1 ... hud=1`，暂停帧
`confirmed=0 hud=0 target=0`，恢复后回到同一位置且仍确认合成。它**没有**在其它房间、全屏特效与硬切上验证过；
烟雾、火焰、水面、后处理会不会被误判成 HUD 仍要在游戏里看日志才能回答。

验证用的开关是 `LARECOMP_SB_TRACE=1`（默认关闭，`exec.c` 的 `sb_trace_*`），每呈现一帧打一行：

```
[sb] frame=N confirmed=0|1 target=N width=N height=N hud=0|1
```

`width` / `height` 是场景图被合成时的着色尺寸，不是窗口尺寸；`target=0` 与 `confirmed=0` 一起表示这一帧没有确认
合成，不是「合成到目标 0」。

## 数据契约

`upscaler.h` 的 `UpInputs` 就是一帧交给超分的全部输入，单位与含义都写死：

```c
typedef struct {
    int32_t  render_w, render_h;   // 场景图的着色尺寸（运动矢量用这个尺度）
    int32_t  out_w, out_h;         // 输出尺寸（窗口或超分目标）
    float    jitter_x, jitter_y;   // 渲染像素，未归一化，只加一次
    bool     has_exposure;         // false 时交给 SDK 自动曝光，不要填 1.0
    float    exposure;
    uint64_t color_frame;          // 颜色所属帧号
    uint64_t depth_frame;          // 深度所属帧号（不等即无效）
    uint64_t motion_frame;         // 运动矢量所属帧号（不等即无效）
    bool     depth_valid;          // 同帧且已被屏障覆盖
    bool     motion_valid;         // 单位/符号/尺度已校验
    bool     reactive_per_pixel;   // 有逐像素 R8_UNORM 掩码才为 true
    bool     cut;                  // 本帧为剪辑
    bool     first_frame;          // 后端还没画过任何一帧
    bool     history_reset;        // 调用方丢掉了历史目标
    UpSdkState sdk[UPMODE_COUNT];  // 探测结果，逐模式
} UpInputs;
```

数据规则：

- **运动矢量在渲染分辨率像素里**，方向是**当前像素 → 上一帧位置**（`prev - current`），不是归一化坐标，不是输出
  分辨率像素，也不含 jitter。
- **jitter 只加一次**：加在场景 pass 的投影上，合成时减掉，绝不落到 HUD 上，也不能被 SDK 再加一次。相位用亚像素
  Halton 序列。本轮 `jitter_x/y` 恒为 0，场景投影未被改动。
- **没有曝光纹理就走自动曝光**：`has_exposure = false`，由 SDK 自己估曝光，而不是手工填 1.0 再关掉自动曝光。
- **reactive 掩码要么逐像素，要么不给**：`reactive_per_pixel = false` 时整帧不传掩码，而不是传一个恒为 1 的全局值
  ——那会让透明物体按错误的历史混合，表现为拖影。
- **帧号必须一致**：`depth_frame != color_frame` 或 `motion_frame != color_frame` 一律判无效。游戏每帧整块拷贝主深度，
  拷贝消除会让同一个指针在帧间装着不同内容，所以**指针相同不代表内容同帧**。

`upscaler.h` 的 `UpDecision` 是一帧的结论：`active`（真正跑的模式）、`reason`（请求的模式为什么没跑）、`temporal`
（是否跨帧保留历史）、`history_reset`、`history_valid`、`submit`（是否交给后端执行）。判定是纯函数
（`up_decide`），不碰 SDK、不碰 GPU、不留状态，所以能在主机上用单元测试钉住。

**回落链只有一条：时域 → FSR 1（仅在放大场景）→ Native。** 原生尺寸下 FSR 1 没有事情做，回落到 Native，而不是
FSR 1。被拒绝或回落的帧 `submit` 为 false，什么都不交给后端。

## 各模式的分工

| 模式 | 输入 | 尺寸条件 | 现状 |
|---|---|---|---|
| DLSS SR | 颜色、深度、运动、jitter、曝光（自动） | 仅放大 | 绑定已编入（`DLSS_NGX`），实验路径可提交；运动是估计值、jitter 为 0。本检出已在游戏里跑出 1080p→4K 的源合成（120 / 160 Hz 两轮各 4316 次），实验路径。默认构建以 `sdk-missing` 被拒绝 |
| DLAA | 同上 | **原生模式**：输出 == 渲染 | 判定要求原生，绑定只接受放大，今天两条规则互相排除；DLAA 实际到不了 SDK |
| 时域 FSR | 颜色、深度、运动、jitter，可选 reactive 掩码 | 仅放大 | 契约已定；同样被拒绝 |
| FSR 1 | 仅颜色 | 仅放大 | **已实现**（`post_process()` 已按 `ow > cw+1` 判断） |
| 双线性 / Native | 仅颜色 | 双线性仅放大；Native 恒可用 | **已实现** |

几个容易做错的地方：

- **DLAA 是原生模式**，不是「放大倍率为 1 的 DLSS」。用放大尺寸调 DLAA 会直接失败，必须拒绝而不是悄悄钳制到渲染
  尺寸。本检出的绑定只接受放大，所以 DLAA 即使给了原生尺寸也会被 `eow_dlss_evaluate` 拒绝 —— 这是缺口，不是配置项。
- **DLSS 的质量档位不是开关**。Quality / Balanced / Performance 由「渲染尺寸对输出尺寸」的比例决定，走 SDK 支持的
  渲染输入，不要自己缩放再声称是某个档位。
- **时域模式的回落只能回落到 FSR 1，而且只在放大场景下**。原生尺寸下回落目标是 Native。
- **中间帧与超分正交，而且这里的中间帧不是 NVIDIA 帧生成。** 高刷新的中间帧是标准重放：把本帧记录的 draw
  用同一套参数再画一遍，不调用任何帧生成 SDK。它们**不能**写进时域历史，否则历史里混进重放的图像，下一张真实帧会
  按错误的历史累积。中间帧复用同一份超分历史读，只读不写。

## 能力探测与实际生效原因

`upscale_probe.c` 在**创建设备之前**运行（`device.c` 的 `up_probe_reset` / `up_probe_run`，随后 `pick_device`、
`create_device`，最后 `up_probe_log` 每个模式打一行）。它回答的问题很窄：**本机应用旁边有没有 Streamline 运行时**。

- 先看可执行文件所在目录（便携安装会把运行时放在 `.exe` 旁边），再看 `LARECOMP_UPSCALER_DIR` 指定的目录。
- 只看 `sl.interposer.dll`、`sl.common.dll`、`sl.dlss.dll`、`nvngx_dlss.dll` 这四个文件：interposer、DLSS 插件和 NGX
  载荷都要存在且能加载，interposer 还要能解析出 `slInit` 与 `slSetVulkanInfo`，全部满足才算一个可用的运行时。
  `sl.common.dll` 也会被检查，但它是另外几个文件的依赖，不单独构成通过条件。
- 两个目录的文件**不混用**：两个半装凑不出一个运行时，否则日志说「就绪」而随后绑定会失败。
- 加载后立刻卸载：本轮不调用、不保留句柄。解析导出地址不等于调用，没有 `slInit`、没有 Streamline 对象、没有 GPU
  查询。真绑定（`dlss_ngx.cpp`）**不用**这份探测结论去代替自己的答案：它自己加载核心与技术模块，`ready` 才是它的判词。
- **没有厂商或驱动的白名单**。白名单既漏新卡，也会在驱动更新后误判。没有真绑定、或绑定还没被调用过时，
  `gpu_supported` 与 `technique_reported` 保持 false —— 这是诚实的答案；判定先放一帧进 SDK 取得判词，之后以绑定的
  状态（`not built` / `no runtime` / `unsupported` / `failed` / `ready`）为准。`not built`、`no runtime`、`unsupported`
  这类不会变的判词会一直拒绝（不再重试）；`failed` 只拒一帧就清掉，下一帧再试，免得一次瞬时失败把模式锁死整局。

每种模式都要记录一条**实际生效原因**，而不只是「请求了什么」：

| 原因 | 含义 |
|---|---|
| `ok` | 请求的模式真的在跑 |
| `sdk-missing` | SDK 运行时未加载或版本不符 |
| `sdk-failed` | SDK 已加载但初始化/执行失败 |
| `sdk-no-technique` | SDK 加载成功，但运行时报告不支持该技术 |
| `gpu-unsupported` | 探测结论为该 GPU 不支持 |
| `extents-not-upscaling` | 放大模式要求输出大于渲染 |
| `extents-not-native` | DLAA 要求输出等于渲染 |
| `extents-invalid` | 尺寸为零或负数（调用方的错，拒绝而不是钳制） |
| `no-motion` / `no-depth` | 该帧缺少可信输入 |
| `depth-frame-mismatch` | 深度不属于颜色帧 |
| `motion-frame-mismatch` | 运动矢量不属于颜色帧 |
| `history-reset` | 历史状态变化（已声明；当前判定通过 `history_reset` / `history_valid` 两个布尔表达它，而不是当作原因返回） |

判定先看尺寸（尺寸错是调用方的错，与 SDK 能力无关），再看 SDK 的四个事实（加载 → 调用失败 → GPU → 技术），最后看
本帧输入（运动在前、深度在后，与 SDK 取用顺序一致）。

没有这条日志，「开了 DLSS 但画面没变」就无法归因。`exec.c` 的 `up_decide_present()` 每次运行模式或原因**变化**时打
一行 `[upscaler] requested ... active ... reason ...`，并把同样的两个名字交给菜单的状态行；每帧都打会把日志淹掉。

## 资源、布局与同步

- **布局与访问**按 SDK 契约逐资源设置，不要假设 Vulkan 会为所有资源强制 `GENERAL`。颜色、深度、运动、输出各自需要
  的布局和访问掩码不同，写错的表现是校验层报错或者读到旧内容。`UpTargets` 逐资源带一个布局字段，就是这个原因。
- **屏障**至少覆盖三段：深度（早期与晚期深度写入都要对 SDK 的读取可见）、颜色（颜色附件写入 → SDK 读取）、
  输出（SDK 写入 → 合成/呈现读取）。本检出有 `vk_full_barrier()`，但它是全量屏障，粒度粗；接 SDK 时应做定向依赖。
- **历史失效**：首帧、模式切换、输出尺寸变化（swapchain 重建）、渲染尺寸变化（动态分辨率每次调步）、以及剪辑
  （关卡切换、传送、镜头硬切）。剪辑没有可靠信号，只能用传送钩子（EoW 在 `runtime/hle/warp_other.c`）、场景尺寸
  突变、单帧相机位移超阈值来推断；这属于启发式，必须允许误判，代价是重置一次历史（一帧模糊）而不是持续拖影。
- **present 钩子位**：`device.c` 的 `vk_frame_end()` 在 `rec_QueuePresentKHR` 前后各有一个空函数
  `sl_present_before()` / `sl_present_after()`，本轮什么也不做。填的时候注意两点：钩子要从 `sl.common.dll` 取，
  不经过 interposer（它的代理会改写 `vkCreateDevice` 等入口，而本移植在 UI 线程建设备、在渲染与录制线程提交）；
  录制器开启时 present 不在这个线程上，真正的 `vkQueuePresentKHR` 在录制线程。
- **设备扩展**：`create_device()` 在探测到 Streamline 运行时、或开了菜单的「DLSS（实验性）」（`LARECOMP_DLSS_EXPERIMENTAL=1`
  也行）、且驱动同时提供 `VK_NVX_binary_import` 与 `VK_NVX_image_view_handle` 时才请求这两个扩展（NGX 需要的是图像视图
  而不是图像本身），缺一个就打一行说明原因，不让设备创建失败。真绑定在 `eow_dlss_evaluate` 里创建 NGX 对象，`backend_quit`
  在 `vkDeviceWaitIdle` 之后、销毁设备之前调 `eow_dlss_shutdown` 释放；估计器的图像在同一窗口释放。

## 设置与状态行

- `settings.h` 的 `UPSCALE_*` 增加 `FSR_TEMPORAL`、`DLSS`、`DLAA`、`NATIVE`，`larecomp.ini` 的取值与日志、状态行、
  `up_mode_name()` 用同一套小写连字符名字。
- 每个平台只提供它能跑的默认值：Windows 是 FSR 1，macOS 是 MetalFX；时域模式可以被选中、可以被写进 ini，但永远
  不是默认值。
- `LARECOMP_UPSCALER=<词或 auto>` 覆盖本次运行的取值，不写回文件；未知的词被忽略并打一行。玩家在菜单里选一次就
  结束覆盖。
- 菜单的 Upscaler 行下方，当实际运行的模式与请求的不同时显示 `Running: <模式> (<原因>)`；没有运行过一帧之前不显示，
  所以这一行在旧版本里不存在时也不突兀。
- Windows 上 EoW 另有 `dlss_experimental`（设置 → 画面 → 实验性），写进 `larecomp.ini` 并跨
  启动保留；DLSS 那一行旁边也会显示 `Running:` 行，因为那里才是打开它的地方。

## 命令行模型（模拟，非实测）

`tools/pc_upscale.py` 是一个**规则模型**：它不加载 SDK、不碰 GPU、不跑游戏，只把上面的规则套到命令行数字上，回答
「这一帧该模式能不能跑、实际跑了什么、为什么」。它的输出是判定，不是性能或画质测量。它用自己的一套模式名
（`fsr31`、`fsr-new`、`dlss-sr`），与运行时的 `fsr-temporal`、`dlss` 是同一件事的不同写法。

正常路径：

```bash
python -B tools/pc_upscale.py --mode dlss-sr --render 3840x2160 --out 7680x4320 \
    --sdk --gpu ok --motion --depth
#   requested dlss-sr  active dlss-sr  reason first-frame
#   temporal True  history reset True  history valid True
```

DLAA 用放大尺寸（拒绝，不钳制）：

```bash
python -B tools/pc_upscale.py --mode dlaa --render 3840x2160 --out 7680x4320 \
    --sdk --gpu ok --motion --depth
#   requested dlaa  active fsr1  reason extents-not-native
```

深度跨帧（指针复用，内容不同帧）：

```bash
python -B tools/pc_upscale.py --mode fsr31 --render 1280x720 --out 2560x1440 \
    --sdk --gpu ok --motion --depth --frame 8 --depth-frame 7
#   requested fsr31  active fsr1  reason depth-frame-mismatch
```

运动跨帧、SDK 加载但调用失败：

```bash
python -B tools/pc_upscale.py --mode fsr31 --render 1280x720 --out 2560x1440 \
    --sdk --gpu ok --motion --depth --frame 8 --motion-frame 7
#   requested fsr31  active fsr1  reason motion-frame-mismatch

python -B tools/pc_upscale.py --mode fsr31 --render 1280x720 --out 2560x1440 \
    --sdk --sdk-failed --motion --depth
#   requested fsr31  active fsr1  reason sdk-failed
```

GPU 探测失败与原生尺寸请求放大模式：

```bash
python -B tools/pc_upscale.py --mode fsr31 --render 1280x720 --out 2560x1440 \
    --sdk --gpu unsupported --motion --depth
#   requested fsr31  active fsr1  reason gpu-unsupported

python -B tools/pc_upscale.py --mode dlss-sr --render 3840x2160 --out 3840x2160 \
    --sdk --motion --depth
#   requested dlss-sr  active native  reason extents-not-upscaling
```

非正尺寸直接报错退出（退出码 2），不进入判定：

```bash
python -B tools/pc_upscale.py --mode fsr31 --render 0x2160 --out 2560x1440 --sdk --motion --depth
#   pc_upscale: want a positive WxH, not '0x2160'
```

以上输出都是在本检出上实跑得到的。模型与运行时的规则一致：`--motion-frame` 与颜色帧不等报
`motion-frame-mismatch`，`--sdk-failed` 区分「没加载」和「加载了但失败」，回落链始终是
`时域 → FSR 1 → Native`，FSR 1 只在放大场景出现。

## 运动矢量离线比对（模拟，非实测）

`tools/pc_motion.py` 把上面「数据契约」里的运动矢量规则写成一个可执行的检查：它读一份 JSON 文档，逐个样本比对
`vector` 与 `previous - current`（渲染分辨率像素），不一致时给出**一个**原因名，所以同一份文档永远得到同一个答案。
它不加载 SDK、不碰 GPU、不碰窗口、不读游戏文件，也**不生成**矢量：文档里的位置和矢量要么手写，要么由离线导出
产生，本检出里还没有导出端。

文档形状（`render` 是着色尺寸，`out` 可选，缺省等于 `render`）：

```json
{
  "render": [1280, 720],
  "out": [2560, 1440],
  "tolerance": 0.01,
  "jitter": [0.25, -0.5],
  "samples": [
    {"id": "rock", "current": [637.0, 360.25], "previous": [640.5, 360.25], "vector": [3.5, 0.0]}
  ]
}
```

`tolerance` 是逐分量、绝对、以渲染像素计（缺省 0.01）。拒绝原因按顺序取第一个成立的：

| 原因 | 含义 |
|---|---|
| `flipped-sign` | 写成 `current - previous`，方向反了 |
| `output-scaled` | 正确矢量乘以或除以 `out / render`，即按输出像素算 |
| `normalized-units` | 除以渲染尺寸或其长边，即归一化坐标 |
| `jitter-contaminated` | `previous - current` 又加了一次本帧 jitter |
| `mismatch` | 以上都不是，就是错的（细节给出偏差量） |
| `nonfinite` | 样本里有 NaN 或无穷 |
| `malformed` | 缺字段、类型不对、或不是两个数 |

一个诊断只有在它本身与期望矢量之差超过 `tolerance` 时才算数：没动的像素上所有候选都是零矢量，没有可诊断的东西。
整份文档无法检查（读不到、不是 JSON、没有 `render`、没有样本）时在判任何样本之前就拒绝。

```bash
python -B tools/pc_motion.py samples.json
python -B tools/pc_motion.py samples.json --tolerance 0.05 --json
python -B tools/pc_motion.py -            # 文档从 stdin 读
```

退出码 0 表示全部样本有效，1 表示至少一个无效（输出 `invalid-vectors`），2 表示文档或参数被拒绝。在上面的
`samples` 里再加一条写反方向的样本 `{"id": "sign", "current": [640.0, 360.0], "previous": [637.0, 360.0],
"vector": [3.0, 0.0]}`，本机实跑得到：

```
offline check: positions and vectors only, not a hardware measurement and not a game result
motion check: 2 samples, tolerance 0.01 render pixels, vectors in render pixels (1280x720)
  ok   rock             ok                   vector (3.5, 0.0) is previous - current ((3.5, 0.0))
  FAIL sign             flipped-sign         vector (3.0, 0.0) is current - previous, not previous - current ((-3.0, 0.0))
invalid-vectors 1 of 2
```

这一步进 `tools/check_pc.py`（`--only motion`），20 组用例只验证这个检查器本身的判据，不是游戏结果：它证明的是
「如果拿到这样一份文档，判据会这样回答」，不证明游戏已经产出正确的矢量。M2 的离线检查器（本节与下一节两个）已就绪，
运行时导出端还没有开始，本检出也没有核对过任何真实样本；真实矢量要等导出端落地之后才能比对。

## 帧元数据离线比对（模拟，非实测）

`tools/pc_frame.py` 把「数据契约」里三份输入必须同帧同尺寸这一条写成一个可执行的检查。它读一份帧文档，先逐份判颜色、
深度、运动是否齐全、格式对不对、帧号是不是同一个、尺寸是不是这一帧的 `render`，再把运动样本原样交给
`tools/pc_motion.py`，所以两套原因名完全一致。它同样不加载 SDK、不碰 GPU、不碰窗口、不读游戏文件，也不产生任何输入：
文档要么手写，要么由离线导出产生，本检出里还没有导出端。

文档形状（`out` 可选，缺省等于 `render`；三份输入都必需）：

```json
{
  "render": [1280, 720],
  "out": [2560, 1440],
  "color":  {"frame": 42, "render": [1280, 720]},
  "depth":  {"frame": 42, "render": [1280, 720]},
  "motion": {"frame": 42, "render": [1280, 720],
             "samples": [{"id": "rock", "current": [637.0, 360.25],
                          "previous": [640.5, 360.25], "vector": [3.5, 0.0]}]}
}
```

帧号是 uint64（0 到 2^64 - 1，整数，不是布尔），`render` 是这一帧的着色尺寸。每份输入的判定取第一个成立的原因：

| 原因 | 含义 |
|---|---|
| `missing-input` | 该段或它的 `frame`、`render`、`samples` 缺失（含显式 null） |
| `malformed` | 类型或范围不对：帧号不是 uint64、尺寸不是正整对、样本不是非空列表 |
| `size-mismatch` | 该输入的尺寸不是这一帧的 `render` |
| `stale-input` | 该输入的帧号不是颜色帧号 |
| `ok` | 以上都不是 |

三份输入都 `ok` 且每个运动样本都有效，这一帧才算有效。整份文档无法检查（读不到、不是 JSON、不是对象、没有
`render`、一份输入都没有、`out` / `tolerance` / `jitter` 不合法）时，在判任何输入之前就拒绝。

```bash
python -B tools/pc_frame.py frame.json
python -B tools/pc_frame.py frame.json --json
python -B tools/pc_frame.py - --tolerance 0.05     # 文档从 stdin 读
```

退出码 0 表示帧有效，1 表示无效（`invalid-frame`），2 表示文档或参数被拒绝。本机实跑，把上面文档里的样本再加一条
写反方向的 `{"id": "sign", "current": [640.0, 360.0], "previous": [637.0, 360.0], "vector": [3.0, 0.0]}`：

```
offline check: frame numbers, extents and motion samples only, not a hardware measurement and not a game result
frame check: render 1280x720, out 2560x1440, 3 inputs
  ok   color   ok              frame 42, 1280x720
  ok   depth   ok              frame 42, 1280x720
  ok   motion  ok              frame 42, 1280x720
motion vectors: 1 of 2 invalid, tolerance 0.01 render pixels
  FAIL sign             flipped-sign         vector (3.0, 0.0) is current - previous, not previous - current ((-3.0, 0.0))
invalid-frame: 1 motion vectors rejected
```

把深度换成第 41 帧、把运动写成 2560x1440，同一份文档换成两条各自的理由：

```
frame check: render 1280x720, out 1280x720, 3 inputs
  ok   color   ok              frame 42, 1280x720
  FAIL depth   stale-input     frame 41, not the colour frame 42: another frame's data is stale
  FAIL motion  size-mismatch   frame 42 at 2560x1440, but the frame is 1280x720: motion is in render pixels and colour and depth are shaded there
motion vectors: all 1 samples valid, tolerance 0.01 render pixels
invalid-frame: 2 of 3 inputs rejected
```

这一步也进 `tools/check_pc.py`（`--only frame`，`--quick` 与全量跑同一套用例，因为不需要编译器和驱动），19 组用例只验证
这个检查器本身的判据。它比 `pc_motion.py` 多管一件事——三份输入是否同帧同尺寸——但仍然不证明游戏已经产出可用的
颜色、深度与运动；M2 的导出端未开始，本检出没有核对过任何真实样本。

## 本机实测

RTX 5080，驱动 621.40，Vulkan 1.4.357，游戏版本 1.1.0，本机显示器 3840x2160@160。

### 超分的长序列怎么跑

`tools/check_pc_ingame.py` 的 `--window` / `--hz` / `--upscaler` / `--resolution` / `--dlss-quality` / `--shot-at`
把一次长序列做成一次启动，判据全部读日志自己的行（`[vk] swapchain`、`[scale-real]`、`[dlss]`、`[sb]`）：

```bash
python -B tools/check_pc_ingame.py --source-root <原始数据树> --output <scratch> \
    --window 3840x2160 --hz 60 --upscaler dlss --resolution 2160p --dlss-quality 2 \
    --shot-at 3600,3850,4100,4350,4550
python -B tools/test_pc_ingame.py      # 解析与判据的合成用例，不启动游戏
```

参数含义与 `[scale-real]` 各字段的读法见 [pc-acceptance-zh.md](pc-acceptance-zh.md) 的 4.4 节。一句话概括：
`--hz` 是物理帧率上限（30 / 45 / 60），`--resolution` 是**输出**尺寸，渲染尺寸由 `--dlss-quality` 换算；
`in=` 是着色尺寸，不是渲染目标尺寸。

加 `--video-ini` 时这些开关写进临时设置文件（`fps_cap`、`upscaler`、`dlss_experimental`、`resolution`），走的是菜单
那条路，而不是 `LARECOMP_*` 环境变量。下面「DLSS 的游戏内结果」一节的两轮数字就是这条路跑出来的；「帧率观察」与
「边界状态机」两节是更早的运行，保留为历史记录。

### 帧率观察

| 项目 | 标签 | 结果 |
|---|---|---|
| Match display，3840x2160 | 游戏内实测 | 60.0 fps |
| 4x 档（内部 7680x4320） | 游戏内实测 | 14 到 17 fps |

结论是直接的：8K 输出不能靠把内部渲染提到 8K 来做，必须用低内部分辨率加时域超分。这两行是当前机器的数字，不是
承诺，也不说明别的 GPU 或别的场景会一样。

### DLSS 的游戏内结果（本检出已重跑）

本检出用带 NGX 的构建在同一台机器（RTX 5080，Windows，游戏 1.1.0，Vulkan）上跑过：`--video-ini` 走菜单那条路
（写 `resolution`、`upscaler = dlss`、`dlss_experimental = 1`、`dlss_quality`，不设 `LARECOMP_*`），每轮都留了截图。

| 项目 | 数字 | 读法 |
|---|---|---|
| 输入 → 输出 | 2560x1440 → 3840x2160 | Resolution = 2160p + DLSS 质量档：输出 4K，渲染 1440p，这是真正的 DLSS 放大 |
| 帧率 | 4K 下 60.0 fps | 显示器 160 Hz，游戏自己的 60 步/秒；没有中间帧 |
| GPU 占用 | 约 25% | 悬浮窗的 GPU 条，4K + DLSS 质量档 |

三条必须一起读的限定：

1. **这是本检出的代码，但仍是实验路径。** 早前那版把 DLSS 的输出拷到呈现目标上，绕过了游戏自己的合成，4K 画面相对
   室内场景偏白。本检出改成让游戏自己的合成采样 DLSS 的输出（`up_scene_ov_tex`），分级、色调映射与抖动照常跑；重跑后
   发白不再出现。看截图核对了走动、物品界面与恢复，角色本身正常；见下面的明暗交替一节。所以不声称发布质量。
2. **输入是真实的画面，运动是估计的。** 颜色与深度来自本帧真实的场景 pass，运动矢量来自 `dlss_motion.c` 的画面
   估计，jitter 恒为 0。所以它不是「引擎运动 + 亚像素相位」的完整 DLSS 输入，快速旋转与遮挡边缘会有误差。
这组数字证明「这条路径能出帧、能放大到 4K、能稳 60」，不证明画质、不证明别的场景、也不是发布质量：单场景、单机器。

### 墙与地板交替明暗（历史记录）

早前跑高刷新时出现过**地板和墙的影子交替明暗**：相邻两帧里一帧地板暗、墙的影子亮，下一帧反过来。根因是中间帧的
重放从 CPU 字节读 uniform，而录制帧绑的是 GPU 上 dispatch 结果的副本，同一对帧用了不同的矩阵。

中间帧这套机制已经整块删除（`runtime/nvn/interp.c`、`device.c` 的 `ip_*`、`exec.c` 的重放路径），所以这条现象在
这个构建里不可能出现：`gwc` 的 GPU 副本对所有 stage 一律生效，`uniforms a dispatch writes` 的等待从 185 ms/次降到
10 ms/次，4K 的 GPU 时间从 9.9 ms 降到 2.4 ms。

### 边界状态机（M1）的游戏内结果

一次脚本化运行，1280x720，独立新建存档，`LARECOMP_SB_TRACE=1`，`LARECOMP_SHOT_AT` 取 12 个帧位，
`LARECOMP_WINDOW_SHOT=4700` 加 `LARECOMP_EXIT_AFTER_SHOT=1` 收尾。输入脚本：右推左摇杆 35 帧，按 `+` 6 帧，
按 `B` 6 帧，左推左摇杆 40 帧——即走动、开物品界面、关闭、反向走动。每次启动都用一个 `LARECOMP_SAVE_DIR` 指向的
空存档目录（放在 `output/save` 下，每次运行前新建），否则第二次启动会直接进标题画面，拿不到这些帧。

日志给出 4700 条 `[sb]` 行，帧号 0 到 4699，无重复，退出码 0，无崩溃。逐帧对照截图后确认的四点：

| 观察 | 日志 |
|---|---|
| 首个房间已画出场景，此时还没有 HUD | 2400 帧 `confirmed=1 target=5 width=1408 height=792 hud=0` |
| 走动中，角色在中央、右移、同一位置恢复、再左移 | 3600、3850、4350、4550 帧均为 `confirmed=1 target=5 width=1408 height=792 hud=1` |
| 物品界面打开（暂停背景取代场景） | `confirmed=0 hud=0 target=0` |
| 关闭界面后回到原位置并继续走动 | 恢复后仍逐帧有 `[sb]` 行且重新确认合成，画面与暂停前一致 |

`width=1408 height=792` 是场景纹理的着色尺寸，1280x720 是窗口截图的尺寸。这两组数字都不能说明合成渲染目标本身
多大：日志里的窗口尺寸和 `target=5` 这个编号都不带目标尺寸，所以这里不对目标尺寸下结论。`hud=1` 只在确认合成之后
才可能为 1，所以它同时证明了「先场景、后 HUD」的顺序；暂停两帧的 `confirmed=0` 说明暂停背景没有被当成合成。

看图只能确认角色的位置：3600 在中央，3850 右移，4350 回到暂停前的位置，4550 左移。截图不足以判定相机是否移动，
所以这里也不对镜头运动下结论。

**这一次只覆盖一个场景。** 其它房间、全屏特效（烟雾、火焰、水面、后处理）、硬切与动态分辨率都还没在游戏里逐个核对，
所以 M1 的结论是「在首个房间这条路径上成立」，不是「普遍成立」。

## 验收用例

| 场景 | 期望 |
|---|---|
| SDK 未加载 | 不崩溃，回落 FSR1/双线性，原因 `sdk-missing` |
| SDK 加载但执行失败 | 同上，原因 `sdk-failed`，下一帧继续探测 |
| SDK 报告不支持该技术 | 同上，原因 `sdk-no-technique` |
| GPU 探测失败 | 同上，原因 `gpu-unsupported` |
| 无运动矢量 / 无深度 | 时域模式不启用，回落空间放大，原因 `no-motion` / `no-depth` |
| 深度或运动跨帧 | 判无效，原因 `depth-frame-mismatch` / `motion-frame-mismatch` |
| 运动矢量单位或符号错 | 离线比对判 `invalid-vectors`（不是运行时的原因名），不进入游戏；判据见「运动矢量离线比对」一节的 `tools/pc_motion.py` |
| 深度或运动来自别的帧、或尺寸不对 | 离线帧比对判 `stale-input` / `size-mismatch`，见「帧元数据离线比对」一节的 `tools/pc_frame.py` |
| DLAA 用放大尺寸 | 拒绝，原因 `extents-not-native` |
| 非正尺寸 | 拒绝，原因 `extents-invalid`，回落 Native |
| 原生尺寸请求放大模式 | 拒绝，原因 `extents-not-upscaling`，回落 Native |
| 剪辑 | 历史重置，首帧不插值，下一帧恢复 |
| 窗口或渲染尺寸变化 | 历史重置并重建资源 |
| 首帧 | 允许提交，历史为空（等价于重置） |
| 健康下一帧 | 历史有效，不重置 |
| 帧生成开启 | 中间帧只读历史，不写历史 |
| 失败后恢复 | 回落期间持续探测，恢复后重置一次历史再启用 |

判定引擎、探测、边界状态机、运动矢量离线比对、帧元数据离线比对和 `output_scale.c` 的算术都有单元测试（见
[pc-acceptance-zh.md](pc-acceptance-zh.md) 的步骤表）。**判据仍然只有一条：在游戏里看到它工作。** 干净的构建或安静
的日志不算通过。

## 里程碑

| 里程碑 | 内容 | 状态 |
|---|---|---|
| M0 | 设备创建前的能力探测、判定引擎与实际生效原因日志，画面无变化 | **已完成** |
| M1 | 显式切出「合成之后、HUD 之前」的分界点，只记录不超分 | **已完成，并已在一个场景上游戏内验证**：首个房间、走动、开合物品界面共 4700 帧，走动帧确认合成且 `hud=1`，暂停帧不确认合成，恢复后同一位置继续（见「本机实测」）。其它房间与全屏特效待补 |
| M2 | 导出场景颜色、同帧深度和自生成运动矢量，离线比对单位、符号、尺度 | **部分就绪**：两个离线检查器（`tools/pc_motion.py`、`tools/pc_frame.py`）已就绪并有单元测试；运行时导出端**未开始**，本检出没有核对过任何真实样本 |
| M3 | 时域 FSR 接入该分界点，HUD 在输出尺寸上重绘 | 未开始 |
| M4 | DLSS SR / DLAA 接入，含 jitter、自动曝光与质量档位 | **部分完成，实验路径**：NGX 真绑定与 MS ABI 桥已实现并能编译（`DLSS_NGX=<SDK include>`），直接 NGX 的合成时路径默认关闭（菜单的「DLSS（实验性）」或 `LARECOMP_DLSS_EXPERIMENTAL=1`）。本检出已在 RTX 5080 上用 `--video-ini` 重跑 1920x1080 → 3840x2160，4K 120/160 Hz 目标下两轮各 4700 帧、各 4316 次源合成成功，700 输入帧配 700 / 1167 中间帧，发白已修正；影子闪烁在首个房间里未再出现，其它场景未核对。运动来自画面估计而非引擎，jitter 为 0。DLAA 仍被拒绝 |
| M5 | 更新 FSR 的运行时探测、与帧生成的交互验证 | 未开始（高刷新的中间帧是标准重放，不是帧生成 SDK） |

## 参考

- [NVIDIA Streamline DLSS 编程指南](https://github.com/NVIDIA-RTX/Streamline/blob/main/docs/ProgrammingGuideDLSS.md)
  —— 输入纹理、jitter 相位、自动曝光、历史与失败返回码。
- [AMD FSR SDK 超分技术页](https://gpuopen.com/manuals/fsr_sdk/techniques/super-resolution-upscaler/)
  —— 逐像素运动方向、reactive 掩码、深度与投影约定。
- 本仓库：[pc-recomp-zh.md](pc-recomp-zh.md)（构建与基线验收）、
  [pc-acceptance-zh.md](pc-acceptance-zh.md)（验收矩阵与本机结果）、
  [vulkan-gpu-defaults.md](vulkan-gpu-defaults.md)（逐 GPU 默认值）、
  [architecture.md](architecture.md)（各部分如何拼起来）。

本文没有声称已支持任何一种时域超分，也不虚构 SDK 调用。编译通过只说明代码能进构建，不说明游戏里生效。DLSS 在游戏里
出过帧，本检出的这一版也重跑过，但那是一条默认关闭的实验路径，只有一个场景；影子闪烁只在首个房间被核对过，
所以仍不构成「本检出已支持 DLSS」或发布质量的结论。源码位置按函数名给出，改动后不需要重新核对行号。
