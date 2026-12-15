# Build the launcher's multi-resolution sparkle from the existing FlowBlown wordmark.
# No font, downloaded icon or locally installed graphics editor is required.
param([Parameter(Mandatory)][string]$Output)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$sizes = @(16, 20, 24, 32, 40, 48, 64, 128, 256)
$path = [Drawing.Drawing2D.GraphicsPath]::new()
# A rounded tile with a violet-to-indigo diagonal.
foreach ($arc in @(@(2,2,180),@(69,2,270),@(69,69,0),@(2,69,90))) {
    $path.AddArc($arc[0], $arc[1], 29, 29, $arc[2], 90)
}
$path.CloseFigure()
$tile = [Drawing.Drawing2D.LinearGradientBrush]::new(
    [Drawing.Rectangle]::new(0,0,100,100), [Drawing.Color]::FromArgb(146,112,255),
    [Drawing.Color]::FromArgb(60,52,178), [single]52)
$star = [Drawing.Drawing2D.GraphicsPath]::new()
$star.AddBezier(50,11,53,38,62,47,89,50)
$star.AddBezier(89,50,62,53,53,62,50,89)
$star.AddBezier(50,89,47,62,38,53,11,50)
$star.AddBezier(11,50,38,47,47,38,50,11)
$star.CloseFigure()
$dest = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($dest)
try {
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    $dest.SetLength($offset)
    foreach ($size in $sizes) {
        $frame = [Drawing.Bitmap]::new($size, $size)
        $g = [Drawing.Graphics]::FromImage($frame)
        $png = [IO.MemoryStream]::new()
        try {
            $g.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
            $g.ScaleTransform($size/100.0, $size/100.0)
            $g.FillPath($tile, $path)
            $g.FillPath([Drawing.Brushes]::White, $star)
            $frame.Save($png, [Drawing.Imaging.ImageFormat]::Png)
            $writer.Write([byte]($size % 256))
            $writer.Write([byte]($size % 256))
            $writer.Write([uint16]0)
            $writer.Write([uint16]1)
            $writer.Write([uint16]32)
            $writer.Write([uint32]$png.Length)
            $writer.Write([uint32]$offset)
            $next = $dest.Position
            $dest.Position = $offset
            $writer.Write($png.ToArray())
            $offset = $dest.Position
            $dest.Position = $next
        } finally {
            $png.Dispose()
            $g.Dispose()
            $frame.Dispose()
        }
    }
    [IO.File]::WriteAllBytes($Output, $dest.ToArray())
} finally {
    $writer.Dispose()
    $dest.Dispose()
    $star.Dispose()
    $tile.Dispose()
    $path.Dispose()
}
