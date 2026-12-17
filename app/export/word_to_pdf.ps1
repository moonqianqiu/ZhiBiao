param(
    [Parameter(Mandatory = $true)][string]$Docx,
    [Parameter(Mandatory = $true)][string]$Pdf
)

# Word COM: export a docx to PDF with heading bookmarks.
# Paths come from env vars to avoid quoting/encoding issues with non-ASCII names.
$ErrorActionPreference = 'Stop'
$docxPath = (Resolve-Path -LiteralPath $Docx).Path
$pdfPath = $Pdf
if (Test-Path -LiteralPath $pdfPath) { Remove-Item -LiteralPath $pdfPath -Force }

$word = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    # msoAutomationSecurityForceDisable: never run macros from untrusted documents
    $word.AutomationSecurity = 3
    $doc = $word.Documents.Open($docxPath, $false, $true, $false)
    try {
        # 17 = wdExportFormatPDF; 1 = wdExportCreateHeadingBookmarks
        $doc.ExportAsFixedFormat($pdfPath, 17, $false, 0, 0, 1, 1, 0, $true, $true, 1)
    }
    finally {
        $doc.Close(0)
    }
}
finally {
    if ($null -ne $word) {
        try { $word.Quit(0) } catch {}
        try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) } catch {}
    }
}

if (-not (Test-Path -LiteralPath $pdfPath)) {
    throw "Word did not produce PDF: $pdfPath"
}