# 토글 아이콘(.ico) 생성기: 둥근 사각형 바탕 + 흰색 전원 기호
#   prod.ico = 파란색(일반서버), dev.ico = 주황색(개발서버)
Add-Type -AssemblyName System.Drawing

function New-IconPng([int]$Size, [System.Drawing.Color]$Color) {
    $bmp = New-Object System.Drawing.Bitmap $Size, $Size
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'
    $g.Clear([System.Drawing.Color]::Transparent)

    # 둥근 사각형 바탕
    $r = [single]($Size * 0.22); $m = [single]($Size * 0.04); $w = [single]($Size - 2 * $m)
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $path.AddArc($m, $m, 2 * $r, 2 * $r, 180, 90)
    $path.AddArc($m + $w - 2 * $r, $m, 2 * $r, 2 * $r, 270, 90)
    $path.AddArc($m + $w - 2 * $r, $m + $w - 2 * $r, 2 * $r, 2 * $r, 0, 90)
    $path.AddArc($m, $m + $w - 2 * $r, 2 * $r, 2 * $r, 90, 90)
    $path.CloseFigure()
    $g.FillPath((New-Object System.Drawing.SolidBrush $Color), $path)

    # 전원 기호 (위쪽이 열린 원호 + 세로선)
    $pen = New-Object System.Drawing.Pen ([System.Drawing.Color]::White), ([single]($Size * 0.09))
    $pen.StartCap = 'Round'; $pen.EndCap = 'Round'
    $c = [single]($Size / 2); $rad = [single]($Size * 0.25); $cy = [single]($c + $Size * 0.04)
    $g.DrawArc($pen, $c - $rad, $cy - $rad, 2 * $rad, 2 * $rad, -50, 280)
    $g.DrawLine($pen, $c, [single]($Size * 0.2), $c, $cy)
    $g.Dispose()

    $ms = New-Object System.IO.MemoryStream
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
    return , $ms.ToArray()
}

function Save-Ico([string]$Path, [System.Drawing.Color]$Color) {
    $sizes = 16, 24, 32, 48, 64, 128, 256
    $pngs = $sizes | ForEach-Object { , (New-IconPng $_ $Color) }
    $fs = [System.IO.File]::Create($Path)
    $bw = New-Object System.IO.BinaryWriter $fs
    $bw.Write([uint16]0); $bw.Write([uint16]1); $bw.Write([uint16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    for ($i = 0; $i -lt $sizes.Count; $i++) {
        $s = $sizes[$i]; $dim = if ($s -ge 256) { 0 } else { $s }
        $bw.Write([byte]$dim); $bw.Write([byte]$dim); $bw.Write([byte]0); $bw.Write([byte]0)
        $bw.Write([uint16]1); $bw.Write([uint16]32)
        $bw.Write([uint32]$pngs[$i].Length); $bw.Write([uint32]$offset)
        $offset += $pngs[$i].Length
    }
    foreach ($png in $pngs) { $bw.Write($png) }
    $bw.Close()
}

$dir = Join-Path $PSScriptRoot 'icons'
New-Item -ItemType Directory -Force $dir | Out-Null
Save-Ico (Join-Path $dir 'prod.ico') ([System.Drawing.Color]::FromArgb(37, 99, 235))
Save-Ico (Join-Path $dir 'dev.ico')  ([System.Drawing.Color]::FromArgb(234, 88, 12))
Write-Host "아이콘 생성 완료: $dir"
