# Recho

Recho 是《薩爾達傳說：智慧的再現》的 Windows 桌面啟動器，提供安裝精靈，支援 **90 和 120 FPS 原生執行**。遊戲每幀更新並獨立算繪，不需要插幀。

[简体中文](README.md) · **繁體中文** · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[下載安裝檔](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [查看版本說明](https://github.com/imalti0r/Recho/releases/latest) · [回報問題](https://github.com/imalti0r/Recho/issues)

> 安裝檔不含遊戲本體、更新包、金鑰或存檔。請自備遊戲檔案。目前的 Windows 安裝器要求遊戲版本為 **1.1.0**。

![Recho 遊戲實機畫面](docs/screenshots/gameplay.png)

## 安裝前準備

| 項目 | 需求 |
| --- | --- |
| 系統 | Windows 10 或 11，x64 |
| 處理器 | 支援 AVX2 和 FMA |
| 顯示卡 | 驅動程式支援 Vulkan 1.3 |
| 執行環境 | [.NET 10 桌面執行階段（Windows x64）](https://dotnet.microsoft.com/download/dotnet/10.0) |
| 可用空間 | 從遊戲包安裝約需 12 GB，NSZ 或 XCZ 解壓縮時還需約 7 GB 暫存空間 |

## 首次安裝

1. 執行 `Recho-Setup.exe`，在「遊戲檔案」旁點選「選檔案」，選擇自己的 NSP、XCI、NSZ 或 XCZ 本體檔案。
2. 如果本體是 1.0.x，請在「更新包」中選擇 1.1.0 更新。若檔案已包含 1.1.0 更新，留空即可。
3. 選擇自己的 `prod.keys`，再選一個空資料夾作為安裝位置，點選「開始安裝」。
4. 等待安裝器在本機解包、編譯並準備著色器快取。首次建置可能需要幾十分鐘。完成後開啟安裝目錄中的 `Recho.exe`，點選「開始遊戲」。

已經有解包檔案和配套的 `eowgame.dll`？可以直接選擇遊戲目錄。具體結構見[安裝器說明](tools/desktop/README.md)。

## 開啟 90 或 120 FPS

開啟 `Recho.exe`，在「實際幀率」中選擇 **90** 或 **120**，點選「儲存設定」，再啟動遊戲。預設值為 60 FPS。在 Windows 的「設定 → 系統 → 顯示器 → 進階顯示器」中檢查更新頻率。例如選擇 120 FPS 時，建議將螢幕設為 120 Hz 或更高。

![Recho 啟動器中的實際幀率、解析度和 DLSS 設定](docs/screenshots/launcher.jpg)

如果幀率不穩定，先降低「算繪解析度」。使用相容的 NVIDIA 顯示卡時，也可以啟用 DLSS 超解析度。安裝檔不附帶 DLSS 執行庫。

### 0.3.0 實測

在 RTX 5080、Vulkan、720p 和遊戲 1.1.0 的第一個可操作房間中，每一檔向右推搖桿半秒，放開後等角色停穩，再比較移動距離。

| 目標幀率 | 每秒遊戲更新次數 | 橫向移動距離（遊戲單位） |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

這次測試中，三檔的移動距離差異小於 0.1%。其他場景和解析度下的幀率會隨硬體負載變化。[查看測試方法與結果](docs/pc-acceptance-zh.md)

## 回報問題

請在 [Issues](https://github.com/imalti0r/Recho/issues) 中寫明 Recho 版本、顯示卡型號、驅動程式版本、解析度、幀率設定和重現步驟。可以附上 `eowrecomp.log` 中的相關片段，提交前請隱去個人路徑，不要上傳遊戲檔案、金鑰或存檔。

## 介面語言

安裝器與啟動器提供十種語言。視窗預設跟隨 Windows 的顯示語言，可以在視窗右上角的語言框裡切換，也可以用 `--lang <代碼>` 指定（例如 `--lang ja`）。在已安裝的啟動器裡切換時，同一語言也會寫入 `larecomp.ini` 的 `language`，遊戲內文字與遊戲選單隨之切換；之後仍可在遊戲選單的 Language 一列單獨修改。

## 授權

Recho 程式碼採用 [MIT 授權](LICENSE)。第三方元件遵循各自的授權條款，詳見[第三方聲明](tools/desktop/THIRD_PARTY_NOTICES.txt)和 [Windows 相依套件建置腳本](tools/build_deps_windows.sh)。遊戲及其素材的權利歸各自權利人所有。

## 致謝

感謝 [Peiikai](https://github.com/peiikai) 和 [ReTri](https://github.com/peiikai/ReTri) 的所有貢獻者為 Recho 提供技術基礎。
