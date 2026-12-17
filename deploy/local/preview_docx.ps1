<#
把 docx 转成 PDF、再逐页导 PNG，用来肉眼核对版式。

与后端渲染后端（app/export/render.py）口径一致：Windows 优先本机 Word 的 COM 自动化，
不可用或失败时退回项目里免安装的 LibreOffice（tools/libreoffice）。

用法（在项目根目录）：
  pwsh deploy/local/preview_docx.ps1 data/exports/s2_标书.docx
  pwsh deploy/local/preview_docx.ps1 data/exports/s2_标书.docx -PngPages 6

输出：
  data/exports/_preview/s2_标书.pdf
  data/exports/_preview/s2_标书/page-01.png ...
#>
param(
    [Parameter(Mandatory = $true)][string]$Docx,
    [string]$Out,
    [int]$PngPages = 0
)

$ErrorActionPreference = 'Stop'
$docxPath = (Resolve-Path -LiteralPath $Docx).Path
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$outDir = Join-Path $root 'data\exports\_preview'
New-Item -ItemType Directory -Force $outDir | Out-Null
if (-not $Out) { $Out = Join-Path $outDir ([IO.Path]::GetFileNameWithoutExtension($docxPath) + '.pdf') }
$outParent = Split-Path $Out
New-Item -ItemType Directory -Force $outParent | Out-Null
if (Test-Path -LiteralPath $Out) { Remove-Item -LiteralPath $Out -Force }

$done = $false
try {
    $word = New-Object -ComObject Word.Application
    try {
        $word.Visible = $false
        $word.DisplayAlerts = 0
        $word.AutomationSecurity = 3
        $doc = $word.Documents.Open($docxPath, $false, $true, $false)
        try {
            $doc.ExportAsFixedFormat($Out, 17, $false, 0, 0, 1, 1, 0, $true, $true, 1)
        }
        finally { $doc.Close(0) }
        Write-Host "PDF: $Out  (Word)"
        $done = $true
    }
    finally {
        try { $word.Quit(0) } catch {}
        try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) } catch {}
    }
}
catch {
    Write-Host "Word 不可用，退回 LibreOffice：$($_.Exception.Message)"
}

if (-not $done) {
    $soffice = Join-Path $root 'tools\libreoffice\extracted\program\soffice.exe'
    if (-not (Test-Path $soffice)) { throw 'Word 与 LibreOffice 都不可用' }
    & $soffice --headless --norestore --convert-to pdf --outdir $outParent $docxPath | Out-Null
    $produced = Join-Path $outParent ([IO.Path]::GetFileNameWithoutExtension($docxPath) + '.pdf')
    if ($produced -ne $Out -and (Test-Path $produced)) { Move-Item -Force $produced $Out }
    Write-Host "PDF: $Out  (LibreOffice)"
}

if ($PngPages -gt 0) {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    & $python (Join-Path $PSScriptRoot 'render_pdf.py') $Out $PngPages
}