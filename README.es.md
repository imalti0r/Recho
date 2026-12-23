# Recho

Recho es el lanzador de escritorio para Windows de *The Legend of Zelda: Echoes of Wisdom*. Incluye un asistente de instalación y ejecuta el juego de forma nativa a **90 y 120 FPS**: el juego se actualiza y se dibuja en cada fotograma, sin interpolación.

[简体中文](README.md) · [繁體中文](README.zh-Hant.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · **Español** · [Français](README.fr.md) · [Deutsch](README.de.md) · [Português (Brasil)](README.pt-BR.md) · [Русский](README.ru.md)

[Descargar el instalador](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [Notas de la versión](https://github.com/imalti0r/Recho/releases/latest) · [Informar de un problema](https://github.com/imalti0r/Recho/issues)

> El instalador no contiene el juego, la actualización, las claves ni las partidas guardadas. Aporta tus propios archivos del juego. El instalador de Windows actual requiere la versión **1.1.0** del juego.

![Recho en juego](docs/screenshots/gameplay.png)

## Antes de instalar

| Elemento | Requisito |
| --- | --- |
| Sistema | Windows 10 u 11, x64 |
| Procesador | AVX2 y FMA |
| Tarjeta gráfica | Un controlador con Vulkan 1.3 |
| Entorno de ejecución | [.NET 10 Desktop Runtime (Windows x64)](https://dotnet.microsoft.com/download/dotnet/10.0) |
| Espacio libre | Unos 12 GB para instalar desde un archivo del juego, más unos 7 GB temporales mientras se descomprime un NSZ o XCZ |

## Primera instalación

1. Ejecuta `Recho-Setup.exe`, haz clic en **Seleccionar archivo** junto a «Archivos del juego» y elige tu propio juego base en NSP, XCI, NSZ o XCZ.
2. Si el juego base es 1.0.x, elige la actualización 1.1.0 en «Actualización». Déjalo vacío si el archivo ya incluye la actualización 1.1.0.
3. Elige tu propio `prod.keys`, selecciona una carpeta vacía como ubicación de instalación y haz clic en **Iniciar la instalación**.
4. Espera mientras el instalador descomprime el juego, compila el código y prepara la caché de sombreadores en este equipo. La primera compilación puede tardar decenas de minutos. Cuando termine, abre `Recho.exe` en la carpeta de instalación y haz clic en **Iniciar el juego**.

¿Ya tienes una carpeta descomprimida y su `eowgame.dll`? Elige la carpeta del juego directamente. La estructura se describe en las [notas del instalador](tools/desktop/README.md).

## Activar 90 o 120 FPS

Abre `Recho.exe`, elige **90** o **120** en «Frecuencia de fotogramas real», haz clic en **Guardar la configuración** y luego inicia el juego. El valor predeterminado es 60 FPS. Comprueba la frecuencia de actualización en Windows, en Configuración → Sistema → Pantalla → Pantalla avanzada. Para 120 FPS, pon el monitor a 120 Hz o más.

![Frecuencia de fotogramas, resolución y DLSS en el lanzador de Recho](docs/screenshots/launcher.jpg)

Si la frecuencia de fotogramas es inestable, baja primero la «Resolución de renderizado». Con una tarjeta NVIDIA compatible también puedes activar el escalado DLSS. El instalador no incluye el entorno de ejecución de DLSS.

### Medido en la 0.3.0

En una RTX 5080 con Vulkan a 720p, en la primera sala jugable del juego 1.1.0: empuja el stick a la derecha medio segundo, suéltalo, espera a que el personaje se detenga y compara la distancia recorrida.

| Frecuencia de fotogramas objetivo | Actualizaciones del juego por segundo | Distancia recorrida en horizontal (unidades del juego) |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

En esta prueba las tres frecuencias difieren en menos del 0,1 % de distancia recorrida. En otras escenas y resoluciones la frecuencia depende de la carga del hardware. [Método y resultados de la prueba (en chino)](docs/pc-acceptance-zh.md)

## Informar de problemas

En [Issues](https://github.com/imalti0r/Recho/issues), indica la versión de Recho, la tarjeta gráfica, la versión del controlador, la resolución, la frecuencia de fotogramas y los pasos para reproducirlo. Puedes adjuntar la parte pertinente de `eowrecomp.log`; quita antes las rutas personales y no subas archivos del juego, claves ni partidas guardadas.

## Idioma de la interfaz

El instalador y el lanzador están disponibles en diez idiomas. La ventana usa de forma predeterminada el idioma de Windows; puedes elegir otro en el cuadro de idioma de la esquina superior derecha o indicar `--lang <código>` (por ejemplo, `--lang ja`). Al cambiarlo en el lanzador instalado, el mismo idioma se escribe en la línea `language` de `larecomp.ini`, de modo que el texto del juego y su menú también cambian; después se pueden cambiar por separado en la fila Language del menú del juego.

## Licencia

El código de Recho está bajo la [licencia MIT](LICENSE). Los componentes de terceros siguen sus propias licencias; consulta los [avisos de terceros](tools/desktop/THIRD_PARTY_NOTICES.txt) y el [script de compilación de dependencias para Windows](tools/build_deps_windows.sh). El juego y sus recursos pertenecen a sus respectivos titulares.

## Agradecimientos

Gracias a [Peiikai](https://github.com/peiikai) y a todos los colaboradores de [ReTri](https://github.com/peiikai/ReTri), la base técnica sobre la que está construido Recho.
