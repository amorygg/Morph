<p align="left">
  <img src="morph/static/img/morph-logo.svg" alt="Morph logo" width="48" height="48" />
</p>

# Morph

**Local-first toolkit for PDFs, images, Office docs, and media. Everything runs on your device so your files stay private.**

[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-2B6CB0.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-1C2738.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Local_Server-009688.svg)](https://fastapi.tiangolo.com/)
[![Privacy: 100% Local](https://img.shields.io/badge/Privacy-100%25_Local-1F7A4C.svg)](#privacy--security)
[![Tools](https://img.shields.io/badge/Tools-72_Built--in-5B4BC4.svg)](#main-features)
[![Platform](https://img.shields.io/badge/Platform-Windows_%7C_macOS_%7C_Linux-55657A.svg)](#quick-start)

---

## Main Features

- **Complete PDF Suite:** Merge, split (by page range, target MB size, or bookmarks), visually reorder/rotate pages, compress (lossless, balanced, strong, or target KB), convert (to/from Images, Word, PowerPoint, Excel, Markdown, PDF/A), watermark, page numbers, visual annotations, form filling, signature pad, permanent redaction, OCR, protect/unlock, flatten, grayscale/ink-saver, N-up/booklet, normalize page sizes, and side-by-side text + visual diff.
- **Image & Media Tools:** Convert JPG, PNG, WebP, HEIC, AVIF, BMP, and TIFF; compress by quality or target KB; resize/crop with ID photo presets (`3×4 cm`, `4×6 cm`, `2×2 in`) and solid/blur padding; stamp anti-misuse **ID / KTP Safe Watermarks** (with automatic EXIF/GPS stripping); watermark photos, stitch images or PDF pages into one scrolling image, build photo collage grids, and generate favicon/app icon packs; plus FFmpeg-powered **MP4 to MP3** (with batch & trim), video/audio conversion, 2-pass target-size compression (`8 / 25 / 50 MB`), GIFs, trimming, subtitles, loudness normalization, and thumbnail contact sheets.
- **Office & Data Utilities:** Compress embedded media inside `.pptx`, `.docx`, and `.xlsx` files without breaking layouts, convert Office files to PDF, convert between **Excel (`.xlsx`), CSV, and JSON** (plus pretty-print/minify JSON), build presentations from images, extract embedded images/text, diff Word/JSON/CSV/Markdown files, pack/extract ZIPs, batch rename, verify SHA-256/MD5 checksums, and generate PNG/SVG QR codes.
- **Instant File Inspector & Output Chaining:** Drop any file (or paste screenshots with `Ctrl+V`) to immediately inspect paper sizes (`A0–A6`, `F4 / Folio`, `US Letter`, mixed-page breakdown), dimensions, DPI, EXIF/GPS warnings, Office stats, media codecs, and SHA-256 hashes. Preview PDF/image outputs inline, chain results with **1-click Continue with output**, or revisit any result in **Recent outputs**.
- **Saved Recipes & Watch Folder:** Chain multi-step workflows into one-click presets (e.g., *Portal Upload PDF*, *Shareable Photo*) or point a local watch folder at any tool/recipe for hands-free batch processing.

## Privacy & Security

- **100% offline processing:** Files never leave your computer, and temporary files are cleaned up automatically.
- **Random free localhost port:** Binds strictly to `127.0.0.1` on an automatically chosen port (`20000–60000`) so it never collides with other local web apps.
- **Hardened local server:** Blocks cross-origin browser requests from external websites, serves bundled offline fonts, and applies strict CSP and filename sanitization.

## Quick Start (Selective Setup)

Install **only the tool packs you actually use** (so you don't download heavy libraries you don't need):

```powershell
git clone https://github.com/Antonius-Ricky/Morph.git
cd Morph

# Interactive checklist (pick PDF, Images, Office, MP4->MP3/FFmpeg, OCR, etc.)
python setup.py

# Or pick packs directly in one line:
python setup.py --packs pdf,images,ffmpeg

# Launch Morph
.\.venv\Scripts\python.exe run.py
```

You can also add or install extra packs anytime inside Morph under **System tools → Modular feature packs**.

*(Prefer installing all core Python packages at once instead? Run `python -m venv .venv`, activate it, and `pip install -r requirements.txt`.)*

Optional flags:
- `python run.py --app` — open Morph in a standalone desktop app window (titled **Morph**, no browser address bar)
- `python run.py --no-open` — start without opening a browser tab
- `python run.py --port 45123` — specify a custom port instead of a random one

### Windows Desktop & Start Menu Shortcut

Create native Desktop and Start Menu shortcuts with the Morph icon (launches silently with no console window):

```powershell
.\create-shortcut.ps1
```

## Optional System Tools (Windows)

Core PDF, image, Office compression, data conversion, QR code, diff, checksum, ZIP, and scan tools work out of the box with Python alone. To unlock all optional FFmpeg, LibreOffice, Ghostscript, OCR, Pandoc, and ExifTool actions in one step on Windows:

```powershell
.\install-optional-tools.ps1
```

Or install individual binaries via `winget`:

```powershell
winget install Gyan.FFmpeg
winget install TheDocumentFoundation.LibreOffice
winget install ArtifexSoftware.Ghostscript
winget install UB-Mannheim.TesseractOCR
winget install JohnMacFarlane.Pandoc
winget install OliverBetz.ExifTool
```

Open **System tools** in the Morph sidebar to see live detection status and install commands.

## License

Morph is open-source software licensed under the [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE). Anyone is free to download, run, modify, and self-host it.
