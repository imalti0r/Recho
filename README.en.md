# Recho

Recho is the Windows desktop launcher for *The Legend of Zelda: Echoes of Wisdom*. It ships a setup wizard and runs the game at a native **90 and 120 FPS**: the game updates and draws every frame, with no frame interpolation.

[简体中文](README.md) · [繁體中文](README.zh-Hant.md) · **English** · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[Download the installer](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [Release notes](https://github.com/imalti0r/Recho/releases/latest) · [Report an issue](https://github.com/imalti0r/Recho/issues)

> The installer contains no game, update, keys or save data. Bring your own game files. The current Windows installer requires game version **1.1.0**.

![Recho gameplay](docs/screenshots/gameplay.png)

## Before you install

| Item | Requirement |
| --- | --- |
| System | Windows 10 or 11, x64 |
| Processor | AVX2 and FMA |
| Graphics card | A driver with Vulkan 1.3 |
| Runtime | [.NET 10 Desktop Runtime (Windows x64)](https://dotnet.microsoft.com/download/dotnet/10.0) |
| Free space | About 12 GB to install from a game package, plus about 7 GB of temporary space while an NSZ or XCZ is unpacked |

## First install

1. Run `Recho-Setup.exe`, click **Choose file** next to "Game files" and pick your own NSP, XCI, NSZ or XCZ base game.
2. If the base game is 1.0.x, pick the 1.1.0 update under "Update package". Leave it empty when the file already contains the 1.1.0 update.
3. Pick your own `prod.keys`, choose an empty folder as the install location, then click **Start install**.
4. Wait while the installer unpacks the game, builds the game code and prepares the shader cache on this machine. The first build can take tens of minutes. When it is done, open `Recho.exe` in the install folder and click **Start game**.

Already have an extracted tree and a matching `eowgame.dll`? Pick the game folder instead. The layout is described in the [installer notes](tools/desktop/README.md).

## Turning on 90 or 120 FPS

Open `Recho.exe`, pick **90** or **120** under "Frame rate", click **Save settings**, then start the game. The default is 60 FPS. Check the refresh rate in Windows under Settings → System → Display → Advanced display. For 120 FPS, set the monitor to 120 Hz or higher.

![Frame rate, resolution and DLSS settings in the Recho launcher](docs/screenshots/launcher.jpg)

If the frame rate is unstable, lower "Render resolution" first. With a supported NVIDIA card you can also turn on DLSS upscaling. The installer does not ship the DLSS runtime.

### Measured in 0.3.0

On an RTX 5080 with Vulkan at 720p, in the first playable room of game 1.1.0: push the stick right for half a second, let the character stop, then compare the distance moved.

| Target frame rate | Game updates per second | Distance moved sideways (game units) |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

In this test the three frame rates differ by less than 0.1% in distance moved. Frame rates in other scenes and resolutions vary with the load on your hardware. [Test method and results (Chinese)](docs/pc-acceptance-zh.md)

## Reporting issues

In [Issues](https://github.com/imalti0r/Recho/issues), state the Recho version, graphics card, driver version, resolution, frame rate and the steps to reproduce. You can add the relevant part of `eowrecomp.log`; remove personal paths first, and never upload game files, keys or save data.

## Interface language

The installer and the launcher are shown in ten languages. The window picks the language of your Windows by default; pick another one in the language box at the top right of the window, or pass `--lang <code>` (for example `--lang ja`). Picking one in the installed launcher also sets the `language` line in `larecomp.ini`, so the game's own text and its in-game menu switch with it; the Language row in the in-game menu can still change it separately.

## License

Recho's code is under the [MIT license](LICENSE). Third-party components follow their own licenses; see the [third-party notices](tools/desktop/THIRD_PARTY_NOTICES.txt) and the [Windows dependency build script](tools/build_deps_windows.sh). The game and its assets belong to their respective owners.

## Credits

Thanks to [Peiikai](https://github.com/peiikai) and to all contributors of [ReTri](https://github.com/peiikai/ReTri), the technical base Recho is built on.
