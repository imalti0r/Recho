<#
.SYNOPSIS
  Builds Recho-Setup.exe: the Windows desktop installer/launcher for this checkout.

.DESCRIPTION
  Collects the app this checkout built (eowrecomp.exe) and every DLL it loads from MSYS2's UCRT64 tree, the game code
  builder (the slimmed zig compiler, the gamelib-src headers and the exe's import library: the pieces
  runtime/gamebuild.c needs to build eowgame.dll on the player's machine), adds the fonts the game's text needs, zips
  them into the program's embedded payload, then publishes the WPF front end as one framework-dependent single-file
  executable named Recho-Setup.exe.

  The payload holds no game data: the game's own files are read from the player's tree, or unpacked at install time
  from the player's own NSP / XCI / NSZ / XCZ package (tools/desktop/Engine.cs), never from the installer. Nothing
  NVIDIA ships is bundled either: pass -DlssDll to include a copy of nvngx_dlss.dll the player already has, or leave
  it out and DLSS stays unavailable.

  The compiler comes from tools/fetch_zig.sh (once) and tools/zig_slim.sh (makes build/zig-slim, the -ZigDir default).

  Every run stages into its own fresh folder under build/desktop/<stamp>/ (payload, publish output, MSBuild
  artifacts), so no earlier build is deleted and two runs never share files. Only Recho-Setup.exe is written to
  -OutputDir; nothing else there is touched.

  Needs the .NET 10 SDK (this machine: D:\DevEnv or C:\Program Files\dotnet) and the game built first:
      make -j4 GEN=generated-eow

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools/desktop/package.ps1 `
      -HostExe build/eowrecomp.exe -OutputDir build/desktop

.EXAMPLE
  # DLSS builds: eowrecomp.exe next to nvngx_dlss.dll, that module copied into the payload as well
  powershell -ExecutionPolicy Bypass -File tools/desktop/package.ps1 `
      -HostExe build/win-release/eowrecomp.exe -OutputDir build/desktop -DlssDll D:/ngx/nvngx_dlss.dll

.EXAMPLE
  # Personal build only: keep the GPL codec libraries the local MSYS2 tree happens to have (xvidcore.dll and
  # friends) so the package links, instead of refusing them. That package must not be given to anyone.
  powershell -ExecutionPolicy Bypass -File tools/desktop/package.ps1 `
      -HostExe build/eowrecomp.exe -OutputDir build/desktop -LocalOnly
#>
[CmdletBinding()]
param(
    # The eowrecomp.exe this checkout built and that was tested in game.
    [Parameter(Mandatory = $true)][string]$HostExe,
    # Where Recho-Setup.exe is written.
    [string]$OutputDir = 'build/desktop',
    # MSYS2 UCRT64's bin: the DLLs eowrecomp.exe loads at run time.
    [string]$UcrtBin = 'D:/DevEnv/msys64/ucrt64/bin',
    # Optional: a copy of NVIDIA's DLSS module the player already has (never redistributed by this repository).
    [string]$DlssDll,
    # Extra folders to look in for DLLs (e.g. build/deps-win/bin from `make deps-windows`).
    [string[]]$ExtraBin = @('build/deps-win/bin'),
    # Personal, non-redistributable build: take the GPL codec DLLs (xvidcore.dll, libx264, ...) from the local
    # MSYS2 tree instead of refusing them. Such a package may be used on this machine only and must never be shared.
    [switch]$LocalOnly,
    # The slimmed zig compiler the installed app builds the game code with (tools/fetch_zig.sh, then tools/zig_slim.sh).
    [string]$ZigDir = 'build/zig-slim',
    # Where the per-run staging folder goes (default build/desktop, which git ignores).
    [string]$WorkDir = 'build/desktop'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent $here)
function Say([string]$text) { Write-Host "package: $text" }

# ------------------------------------------------------------------ inputs
if (-not (Test-Path -LiteralPath $HostExe -PathType Leaf)) { throw "HostExe not found: $HostExe (build it first: make -j4 GEN=generated-eow)" }
$HostExe = (Resolve-Path -LiteralPath $HostExe).Path
if (-not (Test-Path -LiteralPath $UcrtBin -PathType Container)) { throw "UcrtBin not found: $UcrtBin (MSYS2's ucrt64/bin)" }
$UcrtBin = (Resolve-Path -LiteralPath $UcrtBin).Path

$work = Join-Path $repo $WorkDir
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + ([guid]::NewGuid().ToString('N').Substring(0, 6))
$stage = Join-Path $work ("stage-" + $stamp)
$publish = Join-Path $work ("publish-" + $stamp)
$artifacts = Join-Path $work ("artifacts-" + $stamp)
$zip = Join-Path $work ("payload-" + $stamp + '.zip')
New-Item -ItemType Directory -Path $stage -Force | Out-Null
New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
Say "stage: $stage"
if (-not (Test-Path -LiteralPath $OutputDir)) { New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null }

# The extra folders come first: build/deps-win is the LGPL FFmpeg a release ships, and UCRT64's own FFmpeg has the
# same DLL names but is GPL (Makefile "dist" looks them up the same way).
$searchDirs = @(($ExtraBin | ForEach-Object { Join-Path $repo $_ }), (Split-Path -Parent $HostExe), $UcrtBin) |
    Where-Object { Test-Path -LiteralPath $_ -PathType Container }

# Windows' own DLLs, and the Vulkan loader (every Vulkan driver installs it in System32): never copied.
$systemDlls = @(
    'kernel32','kernelbase','user32','gdi32','gdiplus','advapi32','shell32','shlwapi','ole32','oleaut32','combase',
    'winmm','ws2_32','wsock32','shcore','comdlg32','uuid','rpcrt4','msvcrt','msvcp_win','ucrtbase','bcrypt','crypt32',
    'secur32','dnsapi','iphlpapi','version','psapi','dbghelp','setupapi','cfgmgr32','dwmapi','uxtheme','comctl32',
    'windowscodecs','mfplat','mf','mfreadwrite','mfuuid','evr','d3d9','d3d11','d3d12','dxgi','dxguid','dinput8',
    'xinput1_4','xinput9_1_0','hid','ntdll','powrprof','userenv','wtsapi32','netapi32','winhttp','wininet','urlmon',
    'imm32','msimg32','opengl32','glu32','vulkan-1','nvapi64','nvngx','_nvngx','propsys','synchronization','avrt',
    'wldap32','authz','normaliz','dwmapi','wintrust','cryptbase','ncrypt','profapi','sspicli','sechost','rpcns4',
    # Windows components the graphics/audio/text stack pulls in; all live in System32 on Windows 10 and 11.
    'bcryptprimitives','dwrite','usp10','d3dcompiler_47','dcomp','d2d1','msctf','textinputframework','oleacc',
    'winsta','winspool','d3d10','d3d10_1','dsound','msacm32','pdh','wevtapi','wlanapi','windows.storage',
    'resourcepolicyclient','twinapi'
)

function Get-PeImports([string]$Path) {
    <# The import table's DLL names (normal and delay-load), read from the file itself: no tool needed. #>
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    if ($bytes.Length -lt 0x100 -or $bytes[0] -ne 0x4D -or $bytes[1] -ne 0x5A) { return @() }
    $pe = [BitConverter]::ToInt32($bytes, 0x3C)
    if ($pe -le 0 -or $pe + 24 -ge $bytes.Length -or $bytes[$pe] -ne 0x50 -or $bytes[$pe + 1] -ne 0x45) { return @() }
    $magic = [BitConverter]::ToUInt16($bytes, $pe + 24)
    $sections = [BitConverter]::ToUInt16($bytes, $pe + 6)
    $optSize = [BitConverter]::ToUInt16($bytes, $pe + 20)
    $dirOff = $pe + 24 + $(if ($magic -eq 0x20B) { 112 } else { 96 })
    $sectionOff = $pe + 24 + $optSize

    $map = New-Object 'System.Collections.Generic.List[object]'
    for ($i = 0; $i -lt $sections; $i++) {
        $off = $sectionOff + 40 * $i
        if ($off + 40 -gt $bytes.Length) { break }
        $virtualSize = [BitConverter]::ToUInt32($bytes, $off + 8)
        $virtualAddress = [BitConverter]::ToUInt32($bytes, $off + 12)
        $rawSize = [BitConverter]::ToUInt32($bytes, $off + 16)
        $rawPointer = [BitConverter]::ToUInt32($bytes, $off + 20)
        $map.Add([pscustomobject]@{ Va = $virtualAddress; Size = [Math]::Max($virtualSize, $rawSize); Raw = $rawPointer })
    }
    function To-Offset([uint32]$rva) {
        foreach ($s in $map) {
            if ($rva -ge $s.Va -and $rva -lt ($s.Va + $s.Size)) { return [int]($rva - $s.Va + $s.Raw) }
        }
        return -1
    }
    function Read-Name([int]$offset) {
        if ($offset -lt 0 -or $offset -ge $bytes.Length) { return $null }
        $end = $offset
        while ($end -lt $bytes.Length -and $bytes[$end] -ne 0) { $end++ }
        return [System.Text.Encoding]::ASCII.GetString($bytes, $offset, $end - $offset)
    }

    $names = New-Object 'System.Collections.Generic.List[string]'
    foreach ($index in @(1, 13)) {  # 1: imports, 13: delay imports
        $entry = $dirOff + 8 * $index
        if ($entry + 8 -gt $bytes.Length) { continue }
        $rva = [BitConverter]::ToUInt32($bytes, $entry)
        if ($rva -eq 0) { continue }
        $offset = To-Offset $rva
        if ($offset -lt 0) { continue }
        $step = $(if ($index -eq 13) { 32 } else { 20 })
        for ($n = 0; $n -lt 4096; $n++) {
            $at = $offset + $step * $n
            if ($at + $step -gt $bytes.Length) { break }
            $nameRva = [BitConverter]::ToUInt32($bytes, $at + 12)
            if ($nameRva -eq 0 -and [BitConverter]::ToUInt32($bytes, $at) -eq 0) { break }
            $name = Read-Name (To-Offset $nameRva)
            if ($name) { $names.Add($name) }
        }
    }
    return $names
}

function Find-Dll([string]$name) {
    foreach ($dir in $searchDirs) {
        $path = Join-Path $dir $name
        if (Test-Path -LiteralPath $path -PathType Leaf) { return (Resolve-Path -LiteralPath $path).Path }
    }
    # UCRT64 names its DLLs in lower case; a differently cased import is the same file.
    foreach ($dir in $searchDirs) {
        $hit = Get-ChildItem -LiteralPath $dir -Filter $name -File -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

# ------------------------------------------------------------------ the app and what it loads
Say "host: $HostExe"
Copy-Item -LiteralPath $HostExe -Destination (Join-Path $stage 'eowrecomp.exe') -Force

$queue = New-Object 'System.Collections.Generic.Queue[string]'
$queue.Enqueue($HostExe)
$seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
$missing = New-Object 'System.Collections.Generic.List[string]'
$localCodecs = New-Object 'System.Collections.Generic.List[string]'
$copied = 0

while ($queue.Count -gt 0) {
    $file = $queue.Dequeue()
    foreach ($import in Get-PeImports $file) {
        $name = $import.ToLowerInvariant()
        if ($systemDlls -contains ($name -replace '\.dll$', '')) { continue }
        if ($name -like 'api-ms-win-*' -or $name -like 'ext-ms-*') { continue }
        if ($name -match '^(lib)?(x264|x265|xvid|postproc)') {
            if (-not $LocalOnly) {
                throw "a GPL codec library ($import) would be in the payload: use the LGPL build (make deps-windows), or -LocalOnly for a personal package you never share"
            }
            if (-not $localCodecs.Contains($import)) { $localCodecs.Add($import) }
        }
        if (-not $seen.Add($name)) { continue }
        $found = Find-Dll $import
        if (-not $found) {
            # A DLL this machine lacks is only fatal when the game needs it at start; the report says which.
            if ($missing -notcontains $import) { $missing.Add($import) }
            continue
        }
        $target = Join-Path $stage (Split-Path -Leaf $found)
        Copy-Item -LiteralPath $found -Destination $target -Force
        $queue.Enqueue($found)
        $copied++
    }
}
Say "app + $copied DLLs"

# The copy loop only sees what the app imports directly; a GPL codec reached through a plugin or a delay load would
# slip past it, so the finished payload is checked again by name.
$gplInStage = Get-ChildItem -LiteralPath $stage -File | Where-Object { $_.Name -match '^(lib)?(x264|x265|xvid|postproc)' }
if ($gplInStage) {
    if (-not $LocalOnly) {
        throw ("a GPL codec library would be in the payload (" + (($gplInStage | ForEach-Object Name) -join ', ') + "): use the LGPL build (make deps-windows), or -LocalOnly for a personal package you never share")
    }
    foreach ($codec in $gplInStage) { if (-not $localCodecs.Contains($codec.Name)) { $localCodecs.Add($codec.Name) } }
}

if ($LocalOnly -and $localCodecs.Count -gt 0) {
    $lines = New-Object 'System.Collections.Generic.List[string]'
    $lines.Add('Recho, personal build.')
    $lines.Add('')
    $lines.Add('This package was made with -LocalOnly and keeps GPL codec libraries taken from the machine it was built on:')
    foreach ($codec in $localCodecs) { $lines.Add('  ' + $codec) }
    $lines.Add('')
    $lines.Add('It is for the person who built it, on that machine. Do not give it away, publish it or upload it.')
    Set-Content -LiteralPath (Join-Path $stage 'LOCAL-ONLY.txt') -Value ($lines -join "`r`n") -Encoding UTF8
    Write-Warning ("personal build only: the payload keeps GPL codec libraries from this machine (" + ($localCodecs -join ', ') + "). Do not give this package to anyone, do not upload it.")
}

foreach ($required in @('SDL3.dll', 'libshaderc_shared.dll')) {
    if (-not (Test-Path -LiteralPath (Join-Path $stage $required))) { throw "the payload has no $required (UcrtBin: $UcrtBin)" }
}
if ($missing.Count -gt 0) {
    Say ("not found on this machine: " + ($missing -join ', '))
    throw "the payload is incomplete: fix UcrtBin or pass -ExtraBin"
}

if ($DlssDll) {
    if (-not (Test-Path -LiteralPath $DlssDll -PathType Leaf)) { throw "DlssDll not found: $DlssDll" }
    Copy-Item -LiteralPath $DlssDll -Destination (Join-Path $stage 'nvngx_dlss.dll') -Force
    Say "nvngx_dlss.dll included (the player's own copy; the driver's _nvngx.dll stays the driver's)"
}

# ------------------------------------------------------------------ the game code builder (runtime/gamebuild.c)
# The installed app builds eowgame.dll from the player's own game files with these, so an install from an NSP / XCI /
# NSZ works without a source checkout or any compiler already on the machine. The compiler is zig, slimmed by
# tools/zig_slim.sh (its runtime libraries built ahead of time: zig/rt/link.rsp).
$zigSource = Join-Path $repo $ZigDir
if (-not (Test-Path -LiteralPath (Join-Path $zigSource 'zig.exe') -PathType Leaf)) {
    throw "the game code compiler is missing: $zigSource (run tools/fetch_zig.sh, then tools/zig_slim.sh with the Makefile's GENFLAGS)"
}
Copy-Item -LiteralPath $zigSource -Destination (Join-Path $stage 'zig') -Recurse -Force
$gamelibSrc = Join-Path $stage 'gamelib-src'
New-Item -ItemType Directory -Path $gamelibSrc -Force | Out-Null
foreach ($name in @('runtime/cpu.h', 'runtime/simd.h', 'runtime/simd_fp.h', 'runtime/gamelib.h', 'tools/gamelib_entry.c')) {
    $from = Join-Path $repo $name
    if (-not (Test-Path -LiteralPath $from -PathType Leaf)) { throw "missing in this checkout: $name" }
    Copy-Item -LiteralPath $from -Destination (Join-Path $gamelibSrc (Split-Path -Leaf $from)) -Force
}
$implib = Join-Path (Split-Path -Parent $HostExe) 'eowrecomp.dll.a'
if (-not (Test-Path -LiteralPath $implib -PathType Leaf)) {
    throw "eowrecomp.dll.a not found next to HostExe ($implib): link eowrecomp.exe first (make -j4 GEN=generated-eow)"
}
Copy-Item -LiteralPath $implib -Destination (Join-Path $stage 'eowrecomp.dll.a') -Force
Copy-Item -LiteralPath (Join-Path $here 'THIRD_PARTY_NOTICES.txt') -Destination (Join-Path $stage 'THIRD_PARTY_NOTICES.txt') -Force
Say ("game code builder: zig ({0:N1} MB), gamelib-src, eowrecomp.dll.a" -f ((Get-ChildItem -LiteralPath (Join-Path $stage 'zig') -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))

# ------------------------------------------------------------------ the game's text needs these (runtime/hle/pl.c, make dist)
$fonts = @(
    @('third_party/fonts/Baloo2/Baloo2-SemiBold.ttf', 'Baloo2-SemiBold.ttf'),
    @('third_party/fonts/Baloo2/OFL.txt', 'Baloo2-OFL.txt'),
    @('third_party/fonts/HyliaSerif/HyliaSerifBeta-Regular.otf', 'HyliaSerifBeta-Regular.otf'),
    @('third_party/fonts/HyliaSerif/README.md', 'HyliaSerif-README.md'),
    @('third_party/fonts/BIZUDPGothic/BIZUDPGothic-Regular.ttf', 'BIZUDPGothic-Regular.ttf'),
    @('third_party/fonts/BIZUDPGothic/OFL.txt', 'BIZUDPGothic-OFL.txt'),
    @('third_party/fonts/NotoSansSC/NotoSansSC-Regular.ttf', 'NotoSansSC-Regular.ttf'),
    @('third_party/fonts/NotoSansSC/OFL.txt', 'NotoSansSC-OFL.txt'),
    @('third_party/fonts/NotoSansTC/NotoSansTC-Regular.ttf', 'NotoSansTC-Regular.ttf'),
    @('third_party/fonts/NotoSansTC/OFL.txt', 'NotoSansTC-OFL.txt'),
    @('third_party/fonts/DejaVu/DejaVuSans.ttf', 'DejaVuSans.ttf'),
    @('third_party/fonts/DejaVu/DejaVuSans-Bold.ttf', 'DejaVuSans-Bold.ttf'),
    @('third_party/fonts/DejaVu/LICENSE', 'DejaVu-LICENSE.txt'),
    @('README.md', 'README.md'),
    @('LICENSE', 'LICENSE'),
    @('tools/recomplauncher.json', 'recomplauncher.json')
)
foreach ($pair in $fonts) {
    $from = Join-Path $repo $pair[0]
    if (-not (Test-Path -LiteralPath $from -PathType Leaf)) { throw "missing in this checkout: $($pair[0])" }
    Copy-Item -LiteralPath $from -Destination (Join-Path $stage $pair[1]) -Force
}
if (Test-Path -LiteralPath (Join-Path $repo 'docs/icon/icon.png') -PathType Leaf) {
    Copy-Item -LiteralPath (Join-Path $repo 'docs/icon/icon.png') -Destination (Join-Path $stage 'icon.png') -Force
}

# ------------------------------------------------------------------ no game data, ever
$forbidden = Get-ChildItem -LiteralPath $stage -Recurse -File | Where-Object {
    $_.Name -match '^(eowgame\.dll|.*\.(nsp|xci|nca|romfs|kip|kipx))$' -or $_.DirectoryName -match '[\\/](romfs|exefs)[\\/]'
}
if ($forbidden) { throw ("the payload must hold no game data: " + ($forbidden.FullName -join ', ')) }

# ------------------------------------------------------------------ the embedded payload
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $false)
Say ("payload: {0:N1} MB, {1} files" -f ((Get-Item -LiteralPath $zip).Length / 1MB), (Get-ChildItem -LiteralPath $stage -Recurse -File).Count)

# ------------------------------------------------------------------ the front end
$dotnetCmd = Get-Command dotnet -ErrorAction SilentlyContinue
$dotnet = if ($dotnetCmd) { $dotnetCmd.Source } else { $null }
if (-not $dotnet) { throw "dotnet not found: install the .NET 10 SDK" }
$project = Join-Path $here 'Recho.csproj'

Say "publish: single file, win-x64, framework-dependent (Desktop Runtime 10)"
# The staging folders are new for this run, so nothing here is deleted. Build intermediates (obj/, bin/) go to the
# run's own artifacts folder instead of the source tree.
& $dotnet publish $project -c Release -r win-x64 --self-contained false -o $publish `
    --artifacts-path $artifacts `
    -p:PublishSingleFile=true `
    -p:IncludeNativeLibrariesForSelfExtract=true `
    -p:EnableCompressionInSingleFile=false `
    -p:DebugType=None `
    -p:RechoPayload=$zip
if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed ($LASTEXITCODE)" }

$built = Join-Path $publish 'Recho.exe'
if (-not (Test-Path -LiteralPath $built -PathType Leaf)) { throw "publish produced no Recho.exe" }
$setup = Join-Path (Resolve-Path -LiteralPath $OutputDir).Path 'Recho-Setup.exe'
Copy-Item -LiteralPath $built -Destination $setup -Force

$info = Get-Item -LiteralPath $setup
Say ("Recho-Setup.exe: {0:N1} MB" -f ($info.Length / 1MB))
Say $setup
