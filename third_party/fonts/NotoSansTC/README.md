# Noto Sans TC

Noto Sans TC Regular, version 2.004, by Google and Adobe: https://fonts.google.com/noto/specimen/Noto+Sans+TC
(SIL Open Font License 1.1, `OFL.txt`).

It is the game text's Traditional Chinese font on Linux, iOS and Android when no Switch font was imported
(runtime/hle/pl.c). `NotoSansTC-Regular.ttf` is the weight 400 instance of Google Fonts' TrueType
`NotoSansTC[wght].ttf` (`fonttools varLib.instancer NotoSansTC[wght].ttf wght=400 --update-name-table`): the game's
font engine wants TrueType outlines, not the CFF of the Noto Sans CJK most Linux systems carry.
