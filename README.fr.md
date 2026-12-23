# Recho

Recho est le lanceur de bureau Windows de *The Legend of Zelda: Echoes of Wisdom*. Il fournit un assistant d'installation et fait tourner le jeu nativement à **90 et 120 FPS** : le jeu est mis à jour et dessiné à chaque image, sans interpolation.

[简体中文](README.md) · [繁體中文](README.zh-Hant.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · **Français** · [Deutsch](README.de.md) · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[Télécharger l'installateur](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [Notes de version](https://github.com/imalti0r/Recho/releases/latest) · [Signaler un problème](https://github.com/imalti0r/Recho/issues)

> L'installateur ne contient ni le jeu, ni la mise à jour, ni les clés, ni les sauvegardes. Apportez vos propres fichiers du jeu. L'installateur Windows actuel exige la version **1.1.0** du jeu.

![Recho en jeu](docs/screenshots/gameplay.png)

## Avant l'installation

| Élément | Exigence |
| --- | --- |
| Système | Windows 10 ou 11, x64 |
| Processeur | AVX2 et FMA |
| Carte graphique | Un pilote avec Vulkan 1.3 |
| Environnement d'exécution | [.NET 10 Desktop Runtime (Windows x64)](https://dotnet.microsoft.com/download/dotnet/10.0) |
| Espace libre | Environ 12 Go pour installer depuis un fichier du jeu, plus environ 7 Go temporaires pendant la décompression d'un NSZ ou d'un XCZ |

## Première installation

1. Lancez `Recho-Setup.exe`, cliquez sur **Choisir un fichier** à côté de « Fichiers du jeu » et choisissez votre propre jeu de base en NSP, XCI, NSZ ou XCZ.
2. Si le jeu de base est en 1.0.x, choisissez la mise à jour 1.1.0 dans « Mise à jour ». Laissez ce champ vide si le fichier contient déjà la mise à jour 1.1.0.
3. Choisissez votre propre `prod.keys`, un dossier vide comme dossier d'installation, puis cliquez sur **Démarrer l'installation**.
4. Patientez pendant que l'installateur décompresse le jeu, compile le code et prépare le cache de shaders sur cette machine. La première compilation peut prendre plusieurs dizaines de minutes. Une fois terminé, ouvrez `Recho.exe` dans le dossier d'installation et cliquez sur **Démarrer le jeu**.

Vous avez déjà une arborescence décompressée et le `eowgame.dll` correspondant ? Choisissez directement le dossier du jeu. La structure est décrite dans les [notes de l'installateur](tools/desktop/README.md).

## Activer 90 ou 120 FPS

Ouvrez `Recho.exe`, choisissez **90** ou **120** dans « Fréquence d'images réelle », cliquez sur **Enregistrer les paramètres**, puis lancez le jeu. La valeur par défaut est 60 FPS. Vérifiez la fréquence de rafraîchissement dans Windows, sous Paramètres → Système → Écran → Écran avancé. Pour 120 FPS, réglez l'écran sur 120 Hz ou plus.

![Fréquence d'images, résolution et DLSS dans le lanceur Recho](docs/screenshots/launcher.jpg)

Si la fréquence d'images est instable, baissez d'abord la « Résolution de rendu ». Avec une carte NVIDIA compatible, vous pouvez aussi activer la mise à l'échelle DLSS. L'installateur ne fournit pas le runtime DLSS.

### Mesuré en 0.3.0

Sur une RTX 5080, avec Vulkan en 720p, dans la première salle jouable du jeu 1.1.0 : poussez le stick vers la droite pendant une demi-seconde, relâchez, attendez que le personnage s'arrête, puis comparez la distance parcourue.

| Fréquence d'images cible | Mises à jour du jeu par seconde | Distance parcourue sur le côté (unités du jeu) |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

Dans ce test, les trois fréquences diffèrent de moins de 0,1 % en distance parcourue. Dans d'autres scènes et à d'autres résolutions, la fréquence d'images dépend de la charge matérielle. [Méthode et résultats du test (en chinois)](docs/pc-acceptance-zh.md)

## Signaler un problème

Dans [Issues](https://github.com/imalti0r/Recho/issues), indiquez la version de Recho, la carte graphique, la version du pilote, la résolution, la fréquence d'images et les étapes de reproduction. Vous pouvez joindre la partie pertinente de `eowrecomp.log` ; masquez d'abord les chemins personnels et n'envoyez ni fichiers du jeu, ni clés, ni sauvegardes.

## Langue de l'interface

L'installateur et le lanceur sont disponibles en dix langues. La fenêtre suit par défaut la langue de Windows ; vous pouvez en choisir une autre dans la liste de langues en haut à droite de la fenêtre, ou passer `--lang <code>` (par exemple `--lang ja`). Si vous changez de langue dans le lanceur installé, la même langue est écrite dans la ligne `language` de `larecomp.ini` : le texte du jeu et son menu changent aussi, et restent modifiables séparément dans la ligne Language du menu du jeu.

## Licence

Le code de Recho est sous [licence MIT](LICENSE). Les composants tiers suivent leurs propres licences ; voir les [mentions tierces](tools/desktop/THIRD_PARTY_NOTICES.txt) et le [script de compilation des dépendances Windows](tools/build_deps_windows.sh). Le jeu et ses ressources appartiennent à leurs détenteurs respectifs.

## Remerciements

Merci à [Peiikai](https://github.com/peiikai) et à tous les contributeurs de [ReTri](https://github.com/peiikai/ReTri), la base technique sur laquelle Recho est construit.
