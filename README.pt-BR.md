# Recho

Recho é o inicializador de desktop para Windows de *The Legend of Zelda: Echoes of Wisdom*. Ele traz um assistente de instalação e roda o jogo de forma nativa a **90 e 120 FPS**: o jogo é atualizado e desenhado a cada quadro, sem interpolação de quadros.

[简体中文](README.md) · [繁體中文](README.zh-Hant.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md) · [Español](README.es.md) · [Français](README.fr.md) · [Deutsch](README.de.md) · **Português (Brasil)** · [Русский](README.ru.md)

[Baixar o instalador](https://github.com/imalti0r/Recho/releases/latest/download/Recho-Setup.exe) · [Notas da versão](https://github.com/imalti0r/Recho/releases/latest) · [Relatar um problema](https://github.com/imalti0r/Recho/issues)

> O instalador não contém o jogo, a atualização, as chaves nem os dados salvos. Traga seus próprios arquivos do jogo. O instalador do Windows atual exige a versão **1.1.0** do jogo.

![Recho em jogo](docs/screenshots/gameplay.png)

## Antes de instalar

| Item | Requisito |
| --- | --- |
| Sistema | Windows 10 ou 11, x64 |
| Processador | AVX2 e FMA |
| Placa de vídeo | Um driver com Vulkan 1.3 |
| Ambiente de execução | [.NET 10 Desktop Runtime (Windows x64)](https://dotnet.microsoft.com/download/dotnet/10.0) |
| Espaço livre | Cerca de 12 GB para instalar a partir de um arquivo do jogo, mais cerca de 7 GB temporários enquanto um NSZ ou XCZ é descompactado |

## Primeira instalação

1. Execute `Recho-Setup.exe`, clique em **Selecionar arquivo** ao lado de "Arquivos do jogo" e escolha seu próprio jogo base em NSP, XCI, NSZ ou XCZ.
2. Se o jogo base for 1.0.x, escolha a atualização 1.1.0 em "Atualização". Deixe em branco se o arquivo já incluir a atualização 1.1.0.
3. Escolha seu próprio `prod.keys`, selecione uma pasta vazia como pasta de instalação e clique em **Iniciar instalação**.
4. Aguarde enquanto o instalador descompacta o jogo, compila o código e prepara o cache de shaders nesta máquina. A primeira compilação pode levar dezenas de minutos. Quando terminar, abra `Recho.exe` na pasta de instalação e clique em **Iniciar o jogo**.

Já tem uma pasta descompactada e o `eowgame.dll` correspondente? Escolha a pasta do jogo diretamente. A estrutura está descrita nas [notas do instalador](tools/desktop/README.md).

## Ativar 90 ou 120 FPS

Abra `Recho.exe`, escolha **90** ou **120** em "Taxa de quadros real", clique em **Salvar configurações** e inicie o jogo. O padrão é 60 FPS. Confira a taxa de atualização no Windows, em Configurações → Sistema → Tela → Tela avançada. Para 120 FPS, deixe o monitor em 120 Hz ou mais.

![Taxa de quadros, resolução e DLSS no inicializador do Recho](docs/screenshots/launcher.jpg)

Se a taxa de quadros ficar instável, baixe primeiro a "Resolução de renderização". Com uma placa NVIDIA compatível, você também pode ativar o upscaling DLSS. O instalador não traz o runtime do DLSS.

### Medido na 0.3.0

Em uma RTX 5080 com Vulkan a 720p, na primeira sala jogável do jogo 1.1.0: empurre o direcional para a direita por meio segundo, solte, espere o personagem parar e compare a distância percorrida.

| Taxa de quadros alvo | Atualizações do jogo por segundo | Distância percorrida para o lado (unidades do jogo) |
| ---: | ---: | ---: |
| 60 FPS | 59.93 | 2.66685 |
| 90 FPS | 89.87 | 2.66728 |
| 120 FPS | 119.83 | 2.66664 |

Neste teste, as três taxas diferem em menos de 0,1 % na distância percorrida. Em outras cenas e resoluções, a taxa de quadros varia com a carga do hardware. [Método e resultados do teste (em chinês)](docs/pc-acceptance-zh.md)

## Relatar problemas

Em [Issues](https://github.com/imalti0r/Recho/issues), informe a versão do Recho, a placa de vídeo, a versão do driver, a resolução, a taxa de quadros e os passos para reproduzir. Você pode anexar o trecho relevante de `eowrecomp.log`; antes, remova caminhos pessoais e não envie arquivos do jogo, chaves nem dados salvos.

## Idioma da interface

O instalador e o inicializador estão disponíveis em dez idiomas. A janela segue por padrão o idioma do Windows; escolha outro na caixa de idioma no canto superior direito da janela ou passe `--lang <código>` (por exemplo, `--lang ja`). Ao trocar no inicializador instalado, o mesmo idioma também é gravado na linha `language` do `larecomp.ini`, então o texto do jogo e o menu dele mudam junto; a linha Language do menu do jogo continua podendo alterá-lo separadamente.

## Licença

O código do Recho está sob a [licença MIT](LICENSE). Os componentes de terceiros seguem suas próprias licenças; veja os [avisos de terceiros](tools/desktop/THIRD_PARTY_NOTICES.txt) e o [script de compilação das dependências do Windows](tools/build_deps_windows.sh). O jogo e seus recursos pertencem aos respectivos detentores de direitos.

## Agradecimentos

Obrigado a [Peiikai](https://github.com/peiikai) e a todos os colaboradores do [ReTri](https://github.com/peiikai/ReTri), a base técnica sobre a qual o Recho foi construído.
