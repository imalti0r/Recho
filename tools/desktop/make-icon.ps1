<#
.SYNOPSIS
    Compiles docs/icon/icon.ico (the Windows icon resource for the game and the desktop launcher) from a cover image.

.DESCRIPTION
    Pure PowerShell: System.Drawing for the pixels and PNG encoding, no Python, no image tools to install.
    The whole source cover is scaled down to every size Windows asks for (256, 128, 64, 48, 32, 24, 16).
    Each size is stored as a PNG inside the .ico, with a transparent, antialiased rounded-rectangle mask so
    the icon has no hard square corners on the taskbar or desktop.

    Nothing is cropped, redrawn or added: the full cover is kept, lettering included, and the pixels are
    only scaled and alpha-masked. The default crop is the whole 1200x1200 source.

.PARAMETER Source
    Path to the cover image (JPEG/PNG). Required: this repository holds no artwork of its own.

.PARAMETER Output
    Destination .ico. Defaults to docs/icon/icon.ico next to this repository.

.PARAMETER Crop
    Crop rectangle in source pixels, "x,y,width,height". Default "0,0,1200,1200": the whole source cover,
    so nothing is cut off and all of the artwork and lettering is kept.

.PARAMETER Radius
    Corner radius as a fraction of the icon size. Default 0.21.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools/desktop/make-icon.ps1 `
        -Source E:/Folders/Opencode/eow-hfr-20261217/icon-ref.jpg
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string] $Source,

    [string] $Output,

    [string] $Crop = '0,0,1200,1200',

    [double] $Radius = 0.21
)

$ErrorActionPreference = 'Stop'

# Source artwork used to build the icon (1200x1200 cover):
#   https://img1.dancihu.com/2024-06-24/700accdd-717e-d631-3abb-75a158d87f16.jpg
# The image itself stays outside the repository; only the compiled .ico is committed.

$sizes = @(256, 128, 64, 48, 32, 24, 16)

Add-Type -AssemblyName System.Drawing

if (-not $Output) {
    $Output = Join-Path $PSScriptRoot '..\..\docs\icon\icon.ico'
}

if (-not (Test-Path -LiteralPath $Source)) {
    throw "source image not found: $Source"
}

$cropParts = $Crop.Split(',')
if ($cropParts.Count -ne 4) { throw "crop must be 'x,y,width,height': $Crop" }
$cropX = [int] $cropParts[0]
$cropY = [int] $cropParts[1]
$cropW = [int] $cropParts[2]
$cropH = [int] $cropParts[3]
if ($cropW -le 0 -or $cropH -le 0) { throw "crop has no area: $Crop" }

$src = [System.Drawing.Image]::FromFile((Resolve-Path -LiteralPath $Source).Path)
try {
    if ($cropX -lt 0 -or $cropY -lt 0 -or
        $cropX + $cropW -gt $src.Width -or $cropY + $cropH -gt $src.Height) {
        throw ("crop {0} is outside the {1}x{2} source" -f $Crop, $src.Width, $src.Height)
    }

    # Rounded-rectangle alpha mask, one per size. Drawn white-on-black with antialiasing, then used as a
    # multiplier on the alpha channel, so the corners fade out instead of being cut off.
    function New-RoundedMask([int] $size, [double] $radius) {
        $mask = New-Object System.Drawing.Bitmap($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
        $g = [System.Drawing.Graphics]::FromImage($mask)
        try {
            $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
            $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
            $g.Clear([System.Drawing.Color]::Black)
            $r = [float] ($size * $radius)
            $d = [float] ($r * 2)
            $max = [float] ($size - 1)
            $path = New-Object System.Drawing.Drawing2D.GraphicsPath
            $path.AddArc(0, 0, $d, $d, 180, 90)
            $path.AddArc($max - $d, 0, $d, $d, 270, 90)
            $path.AddArc($max - $d, $max - $d, $d, $d, 0, 90)
            $path.AddArc(0, $max - $d, $d, $d, 90, 90)
            $path.CloseFigure()
            $brush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::White)
            try { $g.FillPath($brush, $path) } finally { $brush.Dispose() }
            $path.Dispose()
        } finally { $g.Dispose() }
        return $mask
    }

    # The comma keeps the array whole: without it PowerShell unrolls the bytes into the pipeline and the
    # caller gets one object per byte instead of a byte[].
    function Get-PngBytes([System.Drawing.Bitmap] $bitmap) {
        $stream = New-Object System.IO.MemoryStream
        try {
            $bitmap.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
            return , $stream.ToArray()
        } finally { $stream.Dispose() }
    }

    $images = New-Object System.Collections.ArrayList

    foreach ($size in $sizes) {
        $bitmap = New-Object System.Drawing.Bitmap($size, $size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
        try {
            $g = [System.Drawing.Graphics]::FromImage($bitmap)
            try {
                $g.Clear([System.Drawing.Color]::Transparent)
                $g.CompositingMode = [System.Drawing.Drawing2D.CompositingMode]::SourceCopy
                $g.CompositingQuality = [System.Drawing.Drawing2D.CompositingQuality]::HighQuality
                $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
                $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
                # TileFlipXY keeps the bicubic kernel from pulling black in at the crop edges.
                $attrs = New-Object System.Drawing.Imaging.ImageAttributes
                try {
                    $attrs.SetWrapMode([System.Drawing.Drawing2D.WrapMode]::TileFlipXY)
                    $dest = New-Object System.Drawing.Rectangle(0, 0, $size, $size)
                    $g.DrawImage($src, $dest, $cropX, $cropY, $cropW, $cropH,
                        [System.Drawing.GraphicsUnit]::Pixel, $attrs)
                } finally { $attrs.Dispose() }
            } finally { $g.Dispose() }

            $mask = New-RoundedMask -size $size -radius $Radius
            try {
                $rect = New-Object System.Drawing.Rectangle(0, 0, $size, $size)
                $data = $bitmap.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::ReadWrite,
                    [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
                try {
                    $stride = $data.Stride
                    $bytes = New-Object byte[] ($stride * $size)
                    [System.Runtime.InteropServices.Marshal]::Copy($data.Scan0, $bytes, 0, $bytes.Length)
                    $maskData = $mask.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::ReadOnly,
                        [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
                    try {
                        $maskStride = $maskData.Stride
                        $maskBytes = New-Object byte[] ($maskStride * $size)
                        [System.Runtime.InteropServices.Marshal]::Copy($maskData.Scan0, $maskBytes, 0, $maskBytes.Length)
                    } finally { $mask.UnlockBits($maskData) }

                    # BGRA: alpha is byte 3 of every pixel. Multiply by the mask's red channel.
                    for ($y = 0; $y -lt $size; $y++) {
                        $row = $y * $stride
                        $maskRow = $y * $maskStride
                        for ($x = 0; $x -lt $size; $x++) {
                            $i = $row + $x * 4
                            $coverage = $maskBytes[$maskRow + $x * 4 + 2]
                            if ($coverage -eq 255) { continue }
                            $bytes[$i + 3] = [byte] (([int] $bytes[$i + 3] * $coverage + 127) / 255)
                        }
                    }
                    [System.Runtime.InteropServices.Marshal]::Copy($bytes, 0, $data.Scan0, $bytes.Length)
                } finally { $bitmap.UnlockBits($data) }
            } finally { $mask.Dispose() }

            [void] $images.Add(@{ Size = $size; Png = (Get-PngBytes $bitmap) })
        } finally { $bitmap.Dispose() }
    }
} finally { $src.Dispose() }

# ICONDIR + one ICONDIRENTRY per image + the PNG payloads. 256 px is written as 0, which is how the
# format says "256" (the width and height fields are a single byte each).
$outPath = [System.IO.Path]::GetFullPath($Output)
$outDir = [System.IO.Path]::GetDirectoryName($outPath)
if ($outDir -and -not (Test-Path -LiteralPath $outDir)) {
    [void] (New-Item -ItemType Directory -Path $outDir -Force)
}

$stream = New-Object System.IO.MemoryStream
$writer = New-Object System.IO.BinaryWriter($stream)
try {
    $writer.Write([uint16] 0)                  # reserved
    $writer.Write([uint16] 1)                  # type: icon
    $writer.Write([uint16] $images.Count)

    $offset = 6 + 16 * $images.Count
    foreach ($image in $images) {
        $dim = if ($image.Size -ge 256) { 0 } else { $image.Size }
        $writer.Write([byte] $dim)             # width
        $writer.Write([byte] $dim)             # height
        $writer.Write([byte] 0)                # palette size
        $writer.Write([byte] 0)                # reserved
        $writer.Write([uint16] 1)              # colour planes
        $writer.Write([uint16] 32)             # bits per pixel
        $writer.Write([uint32] $image.Png.Length)
        $writer.Write([uint32] $offset)
        $offset += $image.Png.Length
    }
    foreach ($image in $images) { $writer.Write($image.Png) }
    $writer.Flush()

    [System.IO.File]::WriteAllBytes($outPath, $stream.ToArray())
} finally {
    $writer.Dispose()
    $stream.Dispose()
}

$summary = ($images | ForEach-Object { '{0}px {1:N0} B' -f $_.Size, $_.Png.Length }) -join ', '
Write-Host ("wrote {0} ({1:N0} bytes): {2}" -f $outPath, (Get-Item -LiteralPath $outPath).Length, $summary)
