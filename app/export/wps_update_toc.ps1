param(
    [Parameter(Mandatory = $true)][string]$Docx
)

# WPS Writer COM: update TOC fields in a docx and save the expanded result in place.
# Paths come from arguments to avoid quoting/encoding issues with non-ASCII names.
$ErrorActionPreference = 'Stop'
$docxPath = (Resolve-Path -LiteralPath $Docx).Path

$clsid = [guid]'{000209FF-0000-4B30-A977-D214852036FE}'
$app = $null
try {
    $app = [Activator]::CreateInstance([type]::GetTypeFromCLSID($clsid))
    try { $app.Visible = $false } catch {}
    try { $app.DisplayAlerts = 0 } catch {}
    $doc = $app.Documents.Open($docxPath)
    try {
        $doc.Repaginate()
        $tocCount = 0
        try { $tocCount = $doc.TablesOfContents.Count } catch {}
        for ($t = 1; $t -le $tocCount; $t++) {
            try { $doc.TablesOfContents.Item($t).Update() | Out-Null } catch {}
        }
        if ($tocCount -gt 0) {
            $doc.Repaginate()
            $doc.Save()
            Write-Output "TOC_UPDATED=$tocCount"
        }
        else {
            Write-Output "TOC_UPDATED=0"
        }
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