param(
    [Parameter(Mandatory = $true)][string]$Docx,
    [Parameter(Mandatory = $true)][string]$Pdf
)

# WPS Writer COM: export a docx to PDF and refresh PAGE/NUMPAGES footer fields.
# Paths come from env/arguments to avoid quoting/encoding issues with non-ASCII names.
$ErrorActionPreference = 'Stop'
$docxPath = (Resolve-Path -LiteralPath $Docx).Path
$pdfPath = $Pdf
if (Test-Path -LiteralPath $pdfPath) { Remove-Item -LiteralPath $pdfPath -Force }

# WPS Writer Application Class (portable / installed WPS registers this CLSID).
$clsid = [guid]'{000209FF-0000-4B30-A977-D214852036FE}'
$app = $null
try {
    $app = [Activator]::CreateInstance([type]::GetTypeFromCLSID($clsid))
    try { $app.Visible = $false } catch {}
    try { $app.DisplayAlerts = 0 } catch {}
    $doc = $app.Documents.Open($docxPath)
    try {
        $doc.Repaginate()
        # Refresh PAGE/NUMPAGES fields only in headers/footers. Do NOT call
        # $doc.Fields.Update(): it rebuilds the preset TOC field and changes TOC layout.
        for ($round = 0; $round -lt 2; $round++) {
            for ($i = 1; $i -le $doc.Sections.Count; $i++) {
                $section = $doc.Sections.Item($i)
                for ($j = 1; $j -le 3; $j++) {
                    try { $section.Headers.Item($j).Range.Fields.Update() | Out-Null } catch {}
                    try { $section.Footers.Item($j).Range.Fields.Update() | Out-Null } catch {}
                }
            }
            $doc.Repaginate()
        }
        # 17 = wdFormatPDF; WPS 8.x automation exports PDF through SaveAs.
        $doc.SaveAs($pdfPath, 17)
    }
    finally {
        try { $doc.Close(0) } catch {}
    }
}
finally {
    if ($null -ne $app) {
        try { $app.Quit() } catch {}
        try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app) } catch {}
    }
}

if (-not (Test-Path -LiteralPath $pdfPath)) {
    throw "WPS did not produce PDF: $pdfPath"
}