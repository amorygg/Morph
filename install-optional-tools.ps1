<#
.SYNOPSIS
    Installs optional CLI tools for Morph on Windows via winget.
.DESCRIPTION
    Core PDF, image, Office compression, data conversion, QR code, diff, checksum,
    ZIP, and scan tools work out of the box with Python alone. Run this script if
    you want to unlock FFmpeg, LibreOffice, Ghostscript, Tesseract OCR, Pandoc,
    and ExifTool actions inside Morph.
#>

$packages = @(
    @{ Name = "FFmpeg (video & audio)"; Id = "Gyan.FFmpeg" },
    @{ Name = "LibreOffice (Word/PPT/Excel to PDF)"; Id = "TheDocumentFoundation.LibreOffice" },
    @{ Name = "Ghostscript (PDF/A & extra PDF compression)"; Id = "ArtifexSoftware.Ghostscript" },
    @{ Name = "Tesseract OCR (searchable scans)"; Id = "UB-Mannheim.TesseractOCR" },
    @{ Name = "Pandoc (Markdown/DOCX/HTML/EPUB converter)"; Id = "JohnMacFarlane.Pandoc" },
    @{ Name = "ExifTool (deep metadata removal)"; Id = "OliverBetz.ExifTool" }
)

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Error "winget is not available on this system. Install App Installer from the Microsoft Store first."
    exit 1
}

Write-Host "`nInstalling optional Morph CLI tools via winget...`n" -ForegroundColor Cyan

foreach ($pkg in $packages) {
    Write-Host "-> Installing $($pkg.Name) [$($pkg.Id)]..." -ForegroundColor Yellow
    winget install --id $pkg.Id --exact --accept-source-agreements --accept-package-agreements
}

Write-Host "`nDone! Restart your terminal and Morph (python run.py) to detect the new tools." -ForegroundColor Green
