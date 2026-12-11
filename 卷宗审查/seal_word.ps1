param([string]$DocumentPath,[string]$PdfPath)
$ErrorActionPreference='Stop'
$word=New-Object -ComObject Word.Application
try {
    $word.Visible=$false
    $word.DisplayAlerts=0
    $word.AutomationSecurity=3
    $doc=$word.Documents.Open($DocumentPath,$false,$true,$false)
    try {$doc.ExportAsFixedFormat($PdfPath,17)} finally {$doc.Close(0)}
} finally {$word.Quit()}

