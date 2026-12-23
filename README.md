# Recho

Recho 是《塞尔达传说：智慧的再现》的 Windows 桌面启动器，提供安装向导，支持 **90 和 120 FPS 原生运行**。游戏每帧更新并独立渲染，无需插帧。

**简体中文** · [繁體中文](README.zh-Hant.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[下载安装包](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [查看版本说明](https://github.com/imalti0r/Recho/releases/latest) · [反馈问题](https://github.com/imalti0r/Recho/issues)

> 安装包不含游戏本体、更新包、密钥或存档。请自备游戏文件。当前 Windows 安装器要求游戏版本为 **1.1.0**。

![Recho 游戏实机画面](docs/screenshots/gameplay.png)

## 安装前准备

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10 或 11，x64 |
| 处理器 | 支持 AVX2 和 FMA |
| 显卡 | 驱动支持 Vulkan 1.3 |
| 运行环境 | [.NET 10 桌面运行时（Windows x64）](https://dotnet.microsoft.com/download/dotnet/10.0) |
| 可用空间 | 从游戏包安装约需 12 GB，NSZ 或 XCZ 解压时还需约 7 GB 临时空间 |

## 首次安装

1. 运行 `Recho-Setup.exe`，在「游戏文件」旁点击「选文件」，选择自己的 NSP、XCI、NSZ 或 XCZ 本体文件。
2. 如果本体是 1.0.x，请在「更新包」中选择 1.1.0 更新。若文件已包含 1.1.0 更新，留空即可。
3. 选择自己的 `prod.keys`，再选一个空文件夹作为安装位置，点击「开始安装」。
4. 等待安装器在本机解包、编译并准备着色器缓存。首次构建可能需要几十分钟。完成后打开安装目录中的 `Recho.exe`，点击「开始游戏」。

已有解包文件和配套的 `eowgame.dll`？可直接选择游戏目录。具体结构见[安装器说明](tools/desktop/README.md)。

## 开启 90 或 120 FPS

打开 `Recho.exe`，在「物理帧率」中选择 **90** 或 **120**，点击「保存设置」，再启动游戏。默认值为 60 FPS。在 Windows 的「设置 → 系统 → 显示 → 高级显示」中检查刷新率。例如，选择 120 FPS 时，建议将显示器设为 120 Hz 或更高。

![Recho 启动器中的物理帧率、分辨率和 DLSS 设置](docs/screenshots/launcher.jpg)

如果帧率不稳定，先降低「渲染分辨率」。使用兼容的 NVIDIA 显卡时，也可以启用 DLSS 超分辨率。安装包不附带 DLSS 运行库。

### 0.3.0 实测

在 RTX 5080、Vulkan、720p 和游戏 1.1.0 的首个可操作房间中，每档向右推摇杆半秒，松开后等角色停稳，再比较移动距离。

| 目标帧率 | 每秒游戏更新次数 | 横向移动距离（游戏单位） |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

这次测试中，三档的移动距离差异小于 0.1%。其他场景和分辨率下的帧率会随硬件负载变化。[查看测试方法与结果](docs/pc-acceptance-zh.md)

## 反馈问题

请在 [Issues](https://github.com/imalti0r/Recho/issues) 中写明 Recho 版本、显卡型号、驱动版本、分辨率、帧率档位和复现步骤。可以附上 `eowrecomp.log` 中的相关片段，提交前请隐去个人路径，不要上传游戏文件、密钥或存档。

## 界面语言

安装器与启动器提供十种语言。窗口默认跟随 Windows 的显示语言，可以在窗口右上角的语言框里切换，也可以用 `--lang <代码>` 指定（例如 `--lang ja`）。在已安装的启动器里切换时，同一语言也会写入 `larecomp.ini` 的 `language`，游戏内文本与游戏菜单随之切换；之后仍可在游戏菜单的 Language 一行单独修改。

## 许可

Recho 代码采用 [MIT 许可证](LICENSE)。第三方组件遵循各自的许可条款，详见[第三方声明](tools/desktop/THIRD_PARTY_NOTICES.txt)和 [Windows 依赖构建脚本](tools/build_deps_windows.sh)。游戏及其素材的权利归各自权利人所有。

## 鸣谢

感谢 [Peiikai](https://github.com/peiikai) 和 [ReTri](https://github.com/peiikai/ReTri) 的所有贡献者为 Recho 提供技术基础。
