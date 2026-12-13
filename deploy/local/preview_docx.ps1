<#
把 docx 转成 PDF、再逐页导 PNG，用来肉眼核对版式。

优先用项目里免安装的 LibreOffice（tools/libreoffice），它不受 Office 更新影响；
没有时才退回本机 Word 的 COM 自动化（Office 正在更新/修复时会报 0x80080005）。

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

$soffice = Join-Path $root 'tools\libreoffice\extracted\program\soffice.exe'
if (Test-Path $soffice) {
    & $soffice --headless --norestore --convert-to pdf --outdir (Split-Path $Out) $docxPath | Out-Null
    $produced = Join-Path (Split-Path $Out) ([IO.Path]::GetFileNameWithoutExtension($docxPath) + '.pdf')
    if ($produced -ne $Out -and (Test-Path $produced)) { Move-Item -Force $produced $Out }
    Write-Host "PDF: $Out  (LibreOffice)"
}
else {
    $word = New-Object -ComObject Word.Application
    try {
        $word.Visible = $false
        $word.DisplayAlerts = 0
        $doc = $word.Documents.Open($docxPath, $false, $true)
        $doc.SaveAs2($Out, 17)   # 17 = wdFormatPDF
        $doc.Close(0)
        Write-Host "PDF: $Out  (Word)"
    }
    finally {
        $word.Quit()
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    }
}

if ($PngPages -gt 0) {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    & $python (Join-Path $PSScriptRoot 'render_pdf.py') $Out $PngPages
}
