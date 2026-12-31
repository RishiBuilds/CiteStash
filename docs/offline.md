# Install and verify without internet access

Use a **trusted, clean checkout** and the same OS, architecture and Python
version for preparation and installation. The example targets 64-bit Windows
with Git, PowerShell and CPython 3.13.7 including pip and venv. Check SQLite
3.44+ with FTS5. Node 24.16.0 and npm 11.1.0 are needed to build the UI.
A browser is needed to use it. Automated browser tests also need Node, npm
and installed Chrome. The installed app itself needs neither Node nor npm.

## Prepare once while connected

Run in PowerShell at the checkout root. Use a new kit directory. Build the
UI **before** building the wheel. Otherwise the wheel can serve the API
without the web app. The npm cache is for browser tests only.

```powershell
$kit = (New-Item -ItemType Directory -Path build/phase12-kit -ErrorAction Stop).FullName
git bundle create "$kit\source.bundle" HEAD
Push-Location frontend
npm.cmd ci --ignore-scripts --no-audit --no-fund --cache "$kit\npm"
npm.cmd run build
Pop-Location
python -m pip wheel --wheel-dir "$kit\wheels" ".[dev]" flit_core==4.2.0
python tools/ocr/setup_ocr.py prepare "$kit\ocr" --platform win-64
```

Stop if any step fails. Keep the kit private. The Git bundle contains
repository history. Transfer the kit as a unit to a trusted machine, outside
source folders and vaults. Use a fresh kit for each release. Linux needs
its own wheels and matching browser prerequisites, plus the `linux-64`
[OCR bundle](../tools/ocr/README.md). Do not mix platform wheels.

## Install from the kit

For a disconnected check, disconnect Wi-Fi and Ethernet yourself or use an
isolated test machine. Keep loopback available. From the directory containing
`build`, run the commands below. Change the first path if the kit moved.
A detached HEAD is expected when cloning the local bundle.

```powershell
$kit = (Resolve-Path .\build\phase12-kit).Path
$clean = Join-Path $env:TEMP ("cs-" + [guid]::NewGuid().ToString("N").Substring(0,8))
git clone "$kit\source.bundle" "$clean"
if ($LASTEXITCODE) { throw "Clone failed" }
Set-Location $clean
git status --short
git rev-parse HEAD
python -m venv .venv
if ($LASTEXITCODE) { throw "Virtual environment failed" }
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --find-links "$kit\wheels" citestash
if ($LASTEXITCODE) { throw "Wheel installation failed" }
& $py -m pip check
if ($LASTEXITCODE) { throw "Broken dependencies" }
.\.venv\Scripts\citestash.exe --version
$env:CITESTASH_OCR_HOME = Join-Path $clean "build\ocr"
$env:CITESTASH_REQUIRE_OCR = "1"
& $py tools/ocr/setup_ocr.py install "$kit\ocr" --home "$env:CITESTASH_OCR_HOME"
if ($LASTEXITCODE) { throw "OCR installation failed" }
```

Expect a clean checkout, no broken requirements, Tesseract 5.5.6 and `eng`.
Keep `CITESTASH_OCR_HOME` set to this absolute directory in each new session.
The wheel includes the built UI.

## Verify the installed wheel

In that same PowerShell session, run the synthetic integration tests. Use
a new clone each time. These checks exercise real CLI commands, OCR, the MCP
stdio client, and the production UI on a temporary loopback listener. The
separate developer smoke test requires an editable install and is excluded.

```powershell
foreach ($group in 'import_cli','pdf','image_ocr','docx','pptx','xlsx','search','ask','export','backup','restore','mcp','web') {
    & $py -m unittest discover -s tests -p "test_$group.py" -v
    if ($LASTEXITCODE) { throw "Failed group $group" }
}
$env:CITESTASH_PYTHON = $py
$env:CITESTASH_BROWSER = "chrome"
Push-Location frontend
npm.cmd ci --offline --cache "$kit\npm" --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE) { throw "Offline npm cache incomplete" }
npm.cmd test
if ($LASTEXITCODE) { throw "Browser tests failed" }
Pop-Location
```

Check the output for failures or skips. A missing engine or skipped native
OCR tests leave OCR unverified. Windows may deny symlink creation. To run
the CLI manually, use `.\.venv\Scripts\citestash.exe` in place of `citestash`
in examples. For the web app, run `serve` with a separate vault and an
existing synthetic folder authorized with `--root`. Stop the server with
Ctrl+C. Reconnect when finished.

### Why the two test counts differ

The clean-clone check ran **84 Python tests** from the 13 modules listed
above. Full discovery in the editable development checkout ran **155**.
The other 10 modules contributed 71 tests, including lower-level tests of
parsing, revisions and retrieval, and a smoke test that checks Python loads
the source from the checkout. That last check requires an editable install.
Playwright browser tests are counted separately. Counts refer to the
original offline verification run and may change as tests are added.

## Linux equivalent

Use a matching x86-64 glibc host with Git and Python 3.13+ including venv.
Prepare on Linux using the same build order, Git bundle and npm lockfile.
Use `npm` and `python3`, put Linux wheels in `$kit/linux`, include a matching
pip wheel if venv lacks ensurepip, and prepare OCR with `--platform linux-64`.
For automated browser tests, also prepare the Linux npm cache and Playwright
Chromium with its OS libraries while connected. Set `PLAYWRIGHT_BROWSERS_PATH`
to the same local browser directory during preparation and verification.

With the kit available, install offline from a new working directory.
Set `kit` to its absolute path first.

```sh
git clone "$kit/source.bundle" verify
cd verify
python3 -m venv .venv
py="$PWD/.venv/bin/python"
"$py" -m pip --isolated install --no-index --no-cache-dir --find-links "$kit/linux" citestash
"$py" -m pip check
export CITESTASH_OCR_HOME="$PWD/build/ocr" CITESTASH_REQUIRE_OCR=1
"$py" tools/ocr/setup_ocr.py install "$kit/ocr" --home "$CITESTASH_OCR_HOME"
export CITESTASH_PYTHON="$py"
"$py" -m unittest discover -s tests -p test_mcp.py -v
"$py" -m unittest discover -s tests -p test_web.py -v
```

On minimal Linux without ensurepip, replace the venv creation line with
`python3 -m venv --without-pip .venv` and bootstrap pip before installation
using `PYTHONPATH=$(echo "$kit"/linux/pip-*.whl) .venv/bin/python -m pip install --no-index --no-cache-dir --ignore-installed --find-links "$kit/linux" pip`.
Supply exactly one trusted pip wheel. Repeat the other test groups above
with the Linux interpreter. Use the Linux cache for `npm ci --offline`
inside `frontend`, then run `npm test`.
