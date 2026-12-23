# Recho

Recho는 「젤다의 전설 지혜의 투영」의 Windows 데스크톱 런처입니다. 설치 마법사를 제공하며 **90 및 120 FPS 네이티브 실행**을 지원합니다. 게임은 매 프레임마다 갱신하고 따로 렌더링하므로 프레임 보간이 필요 없습니다.

[简体中文](README.md) · [繁體中文](README.zh-Hant.md) · [English](README.en.md) · [日本語](README.ja.md) · **한국어** · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[설치 파일 다운로드](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [릴리스 노트](https://github.com/imalti0r/Recho/releases/latest) · [문제 신고](https://github.com/imalti0r/Recho/issues)

> 설치 파일에는 게임 본체, 업데이트, 키 파일, 세이브 데이터가 들어 있지 않습니다. 게임 파일은 직접 준비해야 합니다. 현재 Windows 설치 프로그램은 게임 버전 **1.1.0**을 요구합니다.

![Recho 게임 화면](docs/screenshots/gameplay.png)

## 설치 전 준비

| 항목 | 요구 사항 |
| --- | --- |
| 시스템 | Windows 10 또는 11, x64 |
| 프로세서 | AVX2 및 FMA 지원 |
| 그래픽 카드 | Vulkan 1.3을 지원하는 드라이버 |
| 런타임 | [.NET 10 데스크톱 런타임(Windows x64)](https://dotnet.microsoft.com/download/dotnet/10.0) |
| 여유 공간 | 게임 파일로 설치할 때 약 12 GB, NSZ 또는 XCZ 압축 해제 시 약 7 GB의 임시 공간 추가 |

## 처음 설치하기

1. `Recho-Setup.exe`를 실행하고 "게임 파일" 옆의 "파일 선택"을 클릭해 본인의 NSP, XCI, NSZ 또는 XCZ 본체 파일을 선택합니다.
2. 본체가 1.0.x이면 "업데이트"에서 1.1.0 업데이트를 선택합니다. 파일에 1.1.0 업데이트가 이미 들어 있으면 비워 두면 됩니다.
3. 본인의 `prod.keys`를 선택하고, 빈 폴더를 설치 위치로 고른 뒤 "설치 시작"을 클릭합니다.
4. 설치 프로그램이 이 PC에서 압축 해제, 컴파일, 셰이더 캐시 준비를 끝낼 때까지 기다립니다. 첫 빌드는 몇십 분이 걸릴 수 있습니다. 끝나면 설치 폴더의 `Recho.exe`를 열고 "게임 시작"을 클릭합니다.

이미 압축을 푼 파일과 그에 맞는 `eowgame.dll`이 있다면 게임 폴더를 그대로 선택하면 됩니다. 구조는 [설치 프로그램 설명](tools/desktop/README.md)에 있습니다.

## 90 또는 120 FPS 켜기

`Recho.exe`를 열고 "실제 프레임 속도"에서 **90** 또는 **120**을 선택한 뒤 "설정 저장"을 클릭하고 게임을 시작합니다. 기본값은 60 FPS입니다. 주사율은 Windows의 "설정 → 시스템 → 디스플레이 → 고급 디스플레이"에서 확인하세요. 120 FPS를 선택할 때는 모니터를 120 Hz 이상으로 설정하는 것이 좋습니다.

![Recho 런처의 실제 프레임 속도, 해상도, DLSS 설정](docs/screenshots/launcher.jpg)

프레임 속도가 불안정하면 먼저 "렌더링 해상도"를 낮추세요. 호환되는 NVIDIA 그래픽 카드가 있다면 DLSS 업스케일링도 사용할 수 있습니다. 설치 파일에는 DLSS 런타임이 포함되어 있지 않습니다.

### 0.3.0 실측

RTX 5080, Vulkan, 720p, 게임 1.1.0의 첫 번째 조작 가능한 방에서 각 단계마다 스틱을 오른쪽으로 0.5초 누르고, 뗀 뒤 캐릭터가 멈출 때까지 기다린 다음 이동 거리를 비교했습니다.

| 목표 프레임 속도 | 초당 게임 갱신 횟수 | 가로 이동 거리(게임 단위) |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

이 테스트에서 세 단계의 이동 거리 차이는 0.1% 미만입니다. 다른 장면과 해상도에서의 프레임 속도는 하드웨어 부하에 따라 달라집니다. [테스트 방법과 결과](docs/pc-acceptance-zh.md)

## 문제 신고

[Issues](https://github.com/imalti0r/Recho/issues)에 Recho 버전, 그래픽 카드 모델, 드라이버 버전, 해상도, 프레임 속도 단계, 재현 순서를 적어 주세요. `eowrecomp.log`의 관련 부분을 첨부해도 됩니다. 제출 전에 개인 경로는 가리고, 게임 파일, 키 파일, 세이브 데이터는 올리지 마세요.

## 인터페이스 언어

설치 프로그램과 런처는 10개 언어를 제공합니다. 창은 기본적으로 Windows의 표시 언어를 따르며, 창 오른쪽 위의 언어 상자에서 바꾸거나 `--lang <코드>`(예: `--lang ja`)로 지정할 수 있습니다. 설치된 런처에서 언어를 바꾸면 같은 언어가 `larecomp.ini`의 `language` 줄에도 기록되어 게임 내 텍스트와 게임 메뉴도 함께 바뀝니다. 이후에도 게임 메뉴의 Language 항목에서 따로 바꿀 수 있습니다.

## 라이선스

Recho 코드는 [MIT 라이선스](LICENSE)를 따릅니다. 서드파티 구성 요소는 각자의 라이선스를 따르며, [서드파티 고지](tools/desktop/THIRD_PARTY_NOTICES.txt)와 [Windows 의존성 빌드 스크립트](tools/build_deps_windows.sh)를 참고하세요. 게임과 그 소재의 권리는 각 권리자에게 있습니다.

## 감사

Recho의 기술적 기반을 제공해 준 [Peiikai](https://github.com/peiikai)와 [ReTri](https://github.com/peiikai/ReTri)의 모든 기여자에게 감사합니다.
