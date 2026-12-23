# Recho

Recho ist der Windows-Desktop-Launcher für *The Legend of Zelda: Echoes of Wisdom*. Er bringt einen Installationsassistenten mit und führt das Spiel nativ mit **90 und 120 FPS** aus: Das Spiel wird in jedem Bild aktualisiert und gezeichnet, ohne Frame-Interpolation.

[简体中文](README.md) · [繁體中文](README.zh-Hant.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · **Deutsch** · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[Installationsprogramm herunterladen](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [Versionshinweise](https://github.com/imalti0r/Recho/releases/latest) · [Problem melden](https://github.com/imalti0r/Recho/issues)

> Das Installationsprogramm enthält weder Spiel noch Update, Schlüssel oder Spielstände. Bringen Sie Ihre eigenen Spieldateien mit. Das aktuelle Windows-Installationsprogramm erfordert die Spielversion **1.1.0**.

![Recho im Spiel](docs/screenshots/gameplay.png)

## Vor der Installation

| Element | Anforderung |
| --- | --- |
| System | Windows 10 oder 11, x64 |
| Prozessor | AVX2 und FMA |
| Grafikkarte | Ein Treiber mit Vulkan 1.3 |
| Laufzeit | [.NET 10 Desktop Runtime (Windows x64)](https://dotnet.microsoft.com/download/dotnet/10.0) |
| Freier Speicher | Etwa 12 GB bei Installation aus einer Spieldatei, dazu etwa 7 GB vorübergehend beim Entpacken einer NSZ oder XCZ |

## Erste Installation

1. Starten Sie `Recho-Setup.exe`, klicken Sie neben „Spieldateien“ auf **Datei wählen** und wählen Sie Ihr eigenes Basisspiel als NSP, XCI, NSZ oder XCZ.
2. Ist das Basisspiel 1.0.x, wählen Sie unter „Update“ das Update 1.1.0. Lassen Sie das Feld leer, wenn die Datei das Update 1.1.0 bereits enthält.
3. Wählen Sie Ihre eigene `prod.keys`, einen leeren Ordner als Installationsordner und klicken Sie auf **Installation starten**.
4. Warten Sie, während das Installationsprogramm das Spiel entpackt, den Spielcode kompiliert und den Shader-Cache vorbereitet. Der erste Build kann mehrere zehn Minuten dauern. Öffnen Sie danach `Recho.exe` im Installationsordner und klicken Sie auf **Spiel starten**.

Sie haben bereits einen entpackten Ordner und die passende `eowgame.dll`? Dann wählen Sie direkt den Spielordner. Der Aufbau steht in den [Hinweisen zum Installationsprogramm](tools/desktop/README.md).

## 90 oder 120 FPS aktivieren

Öffnen Sie `Recho.exe`, wählen Sie unter „Tatsächliche Bildrate“ **90** oder **120**, klicken Sie auf **Einstellungen speichern** und starten Sie dann das Spiel. Standard ist 60 FPS. Prüfen Sie die Bildwiederholrate in Windows unter Einstellungen → System → Bildschirm → Erweiterte Anzeige. Für 120 FPS stellen Sie den Monitor auf 120 Hz oder höher.

![Bildrate, Auflösung und DLSS im Recho-Launcher](docs/screenshots/launcher.jpg)

Wenn die Bildrate instabil ist, senken Sie zuerst die „Renderauflösung“. Mit einer unterstützten NVIDIA-Karte können Sie auch die DLSS-Hochskalierung aktivieren. Das Installationsprogramm enthält keine DLSS-Laufzeit.

### Gemessen in 0.3.0

Auf einer RTX 5080 mit Vulkan bei 720p im ersten spielbaren Raum von Spiel 1.1.0: den Stick eine halbe Sekunde nach rechts drücken, loslassen, warten bis die Figur steht, dann die zurückgelegte Strecke vergleichen.

| Zielbildrate | Spielaktualisierungen pro Sekunde | Seitlich zurückgelegte Strecke (Spieleinheiten) |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

In diesem Test unterscheiden sich die drei Bildraten um weniger als 0,1 % in der Strecke. In anderen Szenen und Auflösungen hängt die Bildrate von der Hardwarelast ab. [Testmethode und Ergebnisse (auf Chinesisch)](docs/pc-acceptance-zh.md)

## Probleme melden

Geben Sie in [Issues](https://github.com/imalti0r/Recho/issues) die Recho-Version, Grafikkarte, Treiberversion, Auflösung, Bildrate und die Schritte zum Reproduzieren an. Sie können den passenden Ausschnitt aus `eowrecomp.log` anhängen; entfernen Sie vorher persönliche Pfade und laden Sie keine Spieldateien, Schlüssel oder Spielstände hoch.

## Sprache der Oberfläche

Installationsprogramm und Launcher liegen in zehn Sprachen vor. Das Fenster folgt standardmäßig der Sprache von Windows; wählen Sie eine andere im Sprachfeld oben rechts im Fenster oder geben Sie `--lang <Code>` an (zum Beispiel `--lang ja`). Wählen Sie eine Sprache im installierten Launcher, wird sie auch in die Zeile `language` von `larecomp.ini` geschrieben, sodass die Spieltexte und das Spielmenü mitwechseln; in der Zeile Language im Spielmenü lässt sich die Sprache weiterhin getrennt ändern.

## Lizenz

Der Code von Recho steht unter der [MIT-Lizenz](LICENSE). Fremdkomponenten folgen ihren eigenen Lizenzen; siehe die [Hinweise zu Drittanbietern](tools/desktop/THIRD_PARTY_NOTICES.txt) und das [Build-Skript für die Windows-Abhängigkeiten](tools/build_deps_windows.sh). Das Spiel und seine Inhalte gehören den jeweiligen Rechteinhabern.

## Dank

Danke an [Peiikai](https://github.com/peiikai) und alle Mitwirkenden von [ReTri](https://github.com/peiikai/ReTri), der technischen Basis von Recho.
