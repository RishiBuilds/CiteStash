# Local image OCR

CiteStash uses Tesseract 5.5.6 and the English model from
[tessdata_fast 4.1.0](https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0).
The two lock files pin the SHA-256 of the model, micromamba 2.10.0,
the conda-forge engine and its runtime packages for x86-64 Windows and
glibc Linux. The installer runs without administrator privileges.
No OCR executable is selected from PATH.

## Prepare on a connected machine

Use a trusted checkout and Python 3.13.7. Run from the repository root.
Choose `win-64` or `linux-64` for the target. The preparation command is the
only OCR setup step that downloads anything. It needs approximately 235 MB
per platform. Rerunning it checks previously downloaded files.

```sh
python tools/ocr/setup_ocr.py prepare build/bundle --platform win-64
python tools/ocr/setup_ocr.py prepare build/bundle --platform linux-64
```

If CiteStash itself is not yet installed, build its wheel and dependency
wheels on a machine matching the offline OS, architecture and Python version.
Prepare a separate wheel directory for each target.

```sh
python -m pip wheel --wheel-dir build/wheels .
```

Transfer the matching `build/bundle/<platform>` directory, the wheel directory
and the trusted `tools/ocr` directory to the offline machine, keeping their
relative paths. Obtain the script and lock files from a trusted revision
independently of any untrusted media. Keep all files outside import roots.

## Install offline

Use an activated Python environment. For a new installation run
`python -m pip install --no-index --find-links build/wheels citestash`.
For development use the editable installation in AGENTS.md instead.

Choose a **new** private directory outside all sources and vaults. The installer
checks every digest before creating it, extracts the pinned installer into a
temporary directory, runs micromamba with an explicit local package list and
`--offline`, then checks `--version` and `--list-langs`. Expect
`tesseract 5.5.6` and `eng`. A mismatch stops installation. Replace a damaged
artifact from a verified source. Use a fresh destination after a partial install.

Windows PowerShell

```powershell
$env:CITESTASH_OCR_HOME = Join-Path $env:LOCALAPPDATA "CiteStash\tools\ocr"
python tools/ocr/setup_ocr.py install build/bundle --home "$env:CITESTASH_OCR_HOME"
```

Linux

```sh
export CITESTASH_OCR_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/citestash/tools/ocr"
python tools/ocr/setup_ocr.py install build/bundle --home "$CITESTASH_OCR_HOME"
```

These locations are the defaults. For another trusted location, set
`CITESTASH_OCR_HOME` to its absolute path in every session that imports images.
Use `citestash import FOLDER` and `citestash search "word"` as usual.
Do not change the installed engine or models during an import.

English is the default. For additional languages obtain the corresponding
traineddata from the same model release on the connected machine. Verify each
file against its independently trusted SHA-256 before copying it to
`<home>/tessdata/<language>.traineddata`. Set `CITESTASH_OCR_LANGUAGES` to
the installed codes in order, for example `eng+fra`. CiteStash records the
engine and Pillow versions, selected languages and model SHA-256 digests
in the extraction manifest. Changes trigger a new revision on import.

## Evidence and limits

Single-frame PNG, JPEG, BMP, WebP, TIFF and GIF files are supported.
The source limit is 16 MiB and the image limit is 20 million pixels.
Pillow applies EXIF orientation, flattens transparency onto white, and sends
the pixels through stdin. Tesseract runs in single-block mode with a
30-second recognition timeout per image. The two setup probes each have
a five-second timeout. Recognition quality varies with layout and image quality.

Each recognized line has an OCR label and a box around its words in the
full oriented image. In `{"width":760,"height":220,"region":[49,79,465,142]}`,
the region is [left, top, right, bottom] in pixels from the upper left.
Left and top are inclusive, right and bottom exclusive. X increases to the
right and Y down. A successful blank image can have zero passages. Missing
tools or data, invalid images and timeouts fail the file without creating
a version. Fix the issue and repeat the import. Other files still run.

## Scanned and mixed PDFs

Install the updated CiteStash package (including pypdfium2 5.16.1) and use
the same OCR tools and languages as for standalone images. Refresh the wheel
directory for each platform if upgrading an offline installation. Keep the
PDFium and dependency notices included with the wheel when redistributing it.

Run the usual import again. The PDF extraction fingerprint changed, so existing
PDFs are reprocessed on the next import even if the bytes are identical.
Earlier citations still resolve. Each physical page with non-whitespace
extractable text keeps its text and page number. A page with even a small text
layer will not get OCR for embedded images. A text-only PDF can still be
imported without Tesseract.

Only textless pages are rendered, one at a time, with PDFium at 300 DPI.
An OCR citation gives the original one-based page number, the full rotated
render's width and height, the line region in the pixel convention above and
the DPI. Renders stay in memory. A successful OCR pass that finds no text
issues a page warning and contributes no passage.

Each PDF can have up to 500 physical pages and 50 pages requiring OCR.
The render limits are 20 million pixels per page and 250 million per file.
Rendering and recognition share a 120-second budget per file, with at most
30 seconds of recognition per page. Native text extraction is outside that
time budget. A failed page, missing required OCR engine or exceeded limit
fails the whole revision. No partial text or OCR passages are saved. Prior
evidence remains available by citation ID. Retry by importing the folder again.

## Test the local engine

From an editable checkout set `CITESTASH_OCR_HOME` as above and
`CITESTASH_REQUIRE_OCR=1` in the test environment. Run
`python -m unittest discover -s tests -p test_image_ocr.py -v`.
For mixed, rotated and scanned PDFs also run
`python -m unittest discover -s tests -p test_pdf.py -v`.
CI requires native recognition on both platforms. Without either variable,
local tests skip the native OCR integration cases.
