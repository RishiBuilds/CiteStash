# CiteStash

Search your own files and see exactly where each result came from. CiteStash saves extracted text in a local SQLite vault so you can open a passage in the browser, ask a question at the command line, or let an MCP client retrieve cited evidence — all without a model.

[![CI](https://github.com/RishiBuilds/CiteStash/actions/workflows/ci.yml/badge.svg)](https://github.com/RishiBuilds/CiteStash/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-3776AB.svg)](pyproject.toml)

<p align="center">
  <img src="docs/media/demo.gif" alt="Import three Atlas files, search for Atlas, open the 12 April citation, edit Launch.md outside CiteStash, re-import and compare both dates in History" width="640">
  <br>
  <em>15-second demo: import three Atlas files, search, edit Launch.md outside CiteStash, re-import, and compare both cited versions in History.</em>
</p>

## Contents

- [Why CiteStash](#why-citestash)
- [Screenshots](#screenshots)
- [Quickstart](#quickstart)
- [Usage](#usage) ([CLI](#cli) · [Web UI](#web-ui) · [AI tools (MCP)](#ai-tools-mcp))
- [Supported formats](#supported-formats)
- [How it works](#how-it-works)
- [Privacy and security](#privacy-and-security)
- [Known limitations](#known-limitations)
- [Links and license](#links-and-license)

## Why CiteStash

- **Extract once, reuse often.** Files are parsed into a local SQLite vault with FTS5 indexing rather than re-read for every query.
- **Verifiable citations.** Every result returns a readable location and a stable `citestash:v1:` ID pointing back to the saved passage.
- **Immutable history.** Edits and extraction-fingerprint changes create new revisions while earlier citation IDs continue to open earlier saved extracts.
- **Local-first, no model required.** Runs offline after setup without telemetry or hosted inference; the browser UI, CLI, and MCP server all work without an LLM.
- **Agent-ready, read-only.** Exposes a read-only stdio MCP server with path masking and size limits so any compatible AI client can query your vault.

## Screenshots

The demo uses three synthetic Atlas files. After the launch date changes from 12 April to 19 April in a separate text editor and the folder is re-imported, the original citation still opens the 12 April extract.

| Import | Search |
| --- | --- |
| <img src="docs/media/import.png" alt="Re-import report showing one updated file and two unchanged files" width="380"><br>One file updated, two unchanged. | <img src="docs/media/search.png" alt="Atlas search results showing the revised 19 April launch date, a packing list and team notes, each with a citation" width="380"><br>Search returns cited hits for the latest version. |
| **Passage** | **History** |
| <img src="docs/media/passage.png" alt="Opened latest note passage showing 19 April" width="380"><br>Version 2 shows the updated 19 April launch date. | <img src="docs/media/history.png" alt="History view comparing Version 1 and Version 2" width="380"><br>Compare both revisions in **History**. |
| **Earlier citation** | |
| <img src="docs/media/earlier.png" alt="Opened earlier Version 1 citation showing 12 April" width="380"><br>**Version 1 → View passages** still opens the 12 April extract. | |

## Quickstart

Start in a trusted checkout of this repository. These PowerShell commands use 64-bit Windows, CPython 3.13.7 with pip, venv and SQLite 3.44+ with FTS5, Node 24.16.0 and npm 11.1.0. Install dependencies while connected. Node builds the browser assets; skip the block from `Push-Location` through `Pop-Location` if you only need the CLI and MCP.

## Contents

- [Why CiteStash](#why-citestash)
- [Screenshots](#screenshots)
- [Quickstart](#quickstart)
- [Usage](#usage) ([CLI](#cli) · [Web UI](#web-ui) · [AI tools (MCP)](#ai-tools-mcp))
- [Supported formats](#supported-formats)
- [How it works](#how-it-works)
- [Privacy and security](#privacy-and-security)
- [Known limitations](#known-limitations)
- [Links and license](#links-and-license)

## Why CiteStash

- **Extract once, reuse often.** Files are parsed into a local SQLite vault with FTS5 indexing rather than re-read for every query.
- **Verifiable citations.** Every result returns a readable location and a stable `citestash:v1:` ID pointing back to the saved passage.
- **Immutable history.** Edits and extraction-fingerprint changes create new revisions while earlier citation IDs continue to open earlier saved extracts.
- **Local-first, no model required.** Runs offline after setup with no telemetry or hosted inference; the web UI, CLI, and MCP server all work without an LLM.
- **Agent-ready, read-only.** Exposes a read-only stdio MCP server with path masking and size limits so any compatible AI client can query your vault.

## Screenshots

The demo uses three synthetic Atlas files. After `Launch.md` changes from 12 April to 19 April outside CiteStash and is re-imported, the original citation still opens the 12 April extract.

| Import                                                                                                                                                | Search                                                                                                                                                                                               |
| ----------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ![Re-import report showing one updated file and two unchanged files](docs/media/import.png)<br>Re-import reports one updated and two unchanged files. | ![Atlas search results showing the revised 19 April launch date, a packing list and team notes, each with a citation](docs/media/search.png)<br>Search returns cited results for the latest version. |
| **Passage**                                                                                                                                           | **History**                                                                                                                                                                                          |
| ![Opened latest note passage showing 19 April](docs/media/passage.png)<br>Version 2 shows the updated 19 April launch date.                           | ![History view comparing Version 1 and Version 2](docs/media/history.png)<br>Compare both revisions in **History**.                                                                                  |
| **Earlier citation**                                                                                                                                  |                                                                                                                                                                                                      |
| ![Opened earlier Version 1 citation showing 12 April](docs/media/earlier.png)<br>**Version 1 → View passages** still opens the 12 April extract.      |                                                                                                                                                                                                      |

<details>
<summary>Regenerate the screenshots and GIF</summary>

After the quickstart setup, run these commands from the repository root with Chrome installed. The [capture script](frontend/media/capture.mjs) uses the installed Playwright and Pillow packages, a temporary local server, and a disposable Atlas folder. It replaces the five PNGs and GIF in `docs/media/`. Citation IDs and import timestamps vary between runs.

```powershell
npm.cmd --prefix frontend run build
node frontend/media/capture.mjs
```

</details>

## Quickstart

Start in a trusted checkout of this repository. These PowerShell commands use 64-bit Windows, CPython 3.13.7 with pip, venv, and SQLite 3.44+ with FTS5, Node 24.16.0, and npm 11.1.0. Install dependencies while connected. Node builds the browser assets; skip `Push-Location` through `Pop-Location` if you only need the CLI and MCP.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Push-Location frontend
npm.cmd ci --ignore-scripts --no-audit --no-fund
npm.cmd run build
Pop-Location
$cs = (Resolve-Path .\.venv\Scripts\citestash.exe).Path
& $cs --version
```

Expect `citestash 0.1.0.dev0`. Linux users can use the same project with Python 3.13+ and the executables in `.venv/bin`. For images and scanned PDFs, [install Tesseract and language data](tools/ocr/README.md) before import. The text example below works without OCR.

### Try one file

In the same terminal, create a **temporary** folder and a separate vault. The following commands only write synthetic example data.

```powershell
$demo = Join-Path $env:TEMP ("citestash-" + [guid]::NewGuid().ToString("N"))
$notes = (New-Item -ItemType Directory -Path "$demo\Atlas").FullName
$vault = Join-Path $demo "vault"
Set-Content "$notes\Launch.md" "The Atlas launch is scheduled for 12 April at North Pier." -Encoding utf8
& $cs import $notes --vault $vault
& $cs search "Atlas" --vault $vault
& $cs ask "When is the Atlas launch?" --vault $vault
```

The import should report `added=1`. Look for `Atlas/Launch.md · v1 · line 1` and a unique `citestash:v1:` ID. The question returns **Evidence** with the line giving 12 April. Repeat the import to see `unchanged=1`.

<details>
<summary>Keep a persistent vault</summary>

The demo directory is temporary. For ongoing use, choose a private, persistent vault directory outside all sources. Supply it consistently with `--vault`, or omit that flag everywhere to use the per-user default:

- **Windows:** `%LOCALAPPDATA%\CiteStash\vault`
- **Linux:** `$XDG_DATA_HOME/citestash/vault` or `~/.local/share/citestash/vault`

Only run imports against folders you intend to index. Each import scans once. Run it again to pick up changes.

Continue in the same PowerShell session after stopping the demo server with Ctrl+C. These examples reuse the temporary `$demo` and `$vault` created in the quickstart.

## Usage

### CLI

Continue in the same PowerShell session after stopping the demo server with Ctrl+C. These examples reuse the temporary `$demo` and `$vault` created in [Try one file](#try-one-file).

- **Import, search, ask:** see [Try one file](#try-one-file). The CLI returns a nonzero exit code if a scan is incomplete or a file fails.
- **Export cited evidence (JSON / JSONL):**

```powershell
& $cs export "$demo\evidence.json" --vault $vault
& $cs export "$demo\history.jsonl" --history --vault $vault
```

- **Back up a vault:**

```powershell
& $cs backup "$demo\atlas.csbackup" --vault $vault
```

- **Restore a vault:**

```powershell
& $cs restore "$demo\atlas.csbackup" --vault "$demo\restored"
& $cs search "Atlas" --history --vault "$demo\restored"
```

<details>
<summary>Export details and record schema</summary>

Exports contain **plaintext**. Choose an existing private output directory outside the vault and every imported folder. The command reads one vault snapshot, stages output beside its destination, and publishes the completed file. Existing files require `--overwrite`. Linked files and directories are rejected.

By default only the current version of each present file is exported. `--history` also includes earlier revisions and saved evidence from deleted or failed sources. Files without passages contribute no records.

The default format is JSON, except for filenames ending in `.jsonl`. Use `--format json` or `--format jsonl` to override the extension. JSON is an object with `format_version: 1` and a `passages` array. JSONL has one UTF-8 passage object per line and is empty for zero passages.

Both formats use identical records, ordered by registered root path, source path key, version number and zero-based passage ordinal. Each record contains `format_version`, `citation_id`, `citation`, `locator`, `text`, `method`, `root` (alias), `root_id`, `source_path` (relative to that root), `sha256`, `version`, `version_id`, `passage_id`, `ordinal`, `status` and `is_current`. The `status` field describes the source at export time. The `is_current` flag identifies its last saved revision even if the source was subsequently deleted or failed.

</details>

<details>
<summary>Backup and restore details</summary>

**Backup.** Choose an existing private directory outside the vault and all imported folders, with room for two copies of the database during verification. The backup contains **plaintext**, including registered paths, extracted text, history, citation IDs, and the search index. Original files are excluded. Keep a separate backup of those files.

Backup reads committed data through SQLite's online backup API, checks application and schema versions, SQLite integrity, foreign keys, and the full-text index, then rereads the staged backup to verify its manifest and checksum before publishing. Existing regular files require `--overwrite`. Linked destinations are rejected. A handled failure removes temporary output and preserves the previous backup.

Format 1 starts with one LF-terminated JSON line containing `format_version`, `schema_version`, and `sha256`, followed by a standalone SQLite database. SHA-256 covers exactly those bytes. It detects accidental corruption and provides no proof of origin.

**Restore.** Compare the returned ID with the original search. Use a new or empty directory with an existing parent outside imported folders and other vaults. Omit `--vault` to create `atlas.restored` beside the backup. Linked paths and `..` components are rejected.

To replace an existing CiteStash vault, close its clients first and supply `--overwrite`. The destination must use SQLite's `DELETE` journal mode and have no journal or WAL sidecars. Restore stages and checks the new database before atomically replacing the old file. Keep a separate backup if you need the old contents after replacement.

Restore accepts format 1, schema 3, a manifest of at most 4 KiB, and a SQLite payload of at most 16 GiB. It needs temporary space for the snapshot and the rebuilt vault. It checks checksum, page layout, database integrity, schema definitions, foreign keys, citations, and search index, then copies data into a fresh local schema and rebuilds the index. These checks cannot establish who supplied the evidence or whether it is true.

Start the local server (rebuild after frontend changes and restart the server):

Restore preserves recorded source states without accessing original folders. Device and inode bindings are local to a machine and are discarded. Import the original folder explicitly into the restored vault to bind it again. The first scan must see all previously present files before it can establish a new baseline.

</details>

### Web UI

Start the local server after building the frontend (rebuild and restart after changing the frontend):

```powershell
& $cs serve --vault $vault --root $notes --port 0
```

Open the printed loopback URL, paste the private token into **Session token** and select **Unlock vault**. Keep the token out of the address bar — the app sends it in the `Authorization` header and holds it only in memory. Locking or refreshing clears browser access. Stop the server with Ctrl+C to invalidate the token.

- **Search** returns up to 50 matching passages from current, present sources. Select a result to read the full saved text and copy its readable citation and ID. Press Escape or close to return.
- In **Import**, choose a folder authorized via `--root`. Repeat `--root` for multiple folders or omit it to disable browser imports. You can switch screens during a scan. Locking or refreshing discards the report without cancelling the scan.
- In **History**, filter by source status, select **Versions**, then **View passages** to open any saved citation, including deleted or failed sources. A failed first import may have no saved version.

FastAPI serves the shell and local assets from the same origin as the API with no external fonts, analytics, or Vite server. A fresh script nonce and default-deny Content Security Policy restrict the page, and document contents are rendered as text. Without a UI build, only the API is available.

<details>
<summary>Local web API endpoints</summary>

The server binds only to `127.0.0.1` (port `0` selects an available port). Each authorized `--root` must exist and be separate from the vault. Send `Authorization: Bearer <session-token>` with every request. Start with `GET /api/session` to obtain `csrf_token` and the authorized root IDs. The API accepts no filesystem paths for import. A replaced folder requires new authorization.

| Method and path | Result |
| --- | --- |
| `GET /api/session` | Per-launch CSRF token and root names with opaque IDs |
| `POST /api/import/{root_id}` | Completion, counts, up to 100 notices prioritizing failures, and number omitted |
| `GET /api/search?q=Atlas` | Current cited excerpts by default. Add `history=true` for prior versions and deleted sources |
| `GET /api/passages/{citation_id}` | Saved passage text, locator, version, and status |
| `GET /api/sources` | Relative source names and last saved version IDs. Filter by `state` (`present`, `failed`, `deleted`, or `pending`) |
| `GET /api/history/{version_id}` | Revisions of the same source, newest first, with parser versions and first citation IDs where available |
| `GET /api/versions/{version_id}/passages` | Cited excerpts in saved passage order, including historical versions |

The bodyless import `POST` requires both an `Origin` header matching the printed URL and `X-CSRF-Token: <csrf_token>`. The `Host` header must match the listener including its port. Reads accept an absent `Origin` or the exact local origin. Proxy headers and cross-site requests are rejected. Search, sources, history, and version passage lists accept `limit` from 1 to 100. All except search also accept a zero-based `offset`.

Document markup is escaped in JSON and decodes to the saved text. Treat it as untrusted plain text. The API does not serve source files, HTML previews, interactive docs, or external assets.

</details>

### AI tools (MCP)

Masking recognizes Windows drive paths, UNC paths, and common local directories such as `/home/` and `/Users/`. It preserves URLs, HTTP request targets, routes such as `/api/users`, Markdown code spans and fences, and common quoted code literals. This is a heuristic - a route and a local path can look identical, and code or URLs can still contain sensitive details.

</details>

<details>
<summary>MCP limits, pagination, and path masking</summary>

## Supported formats

| Input                           | Location and coverage                                                                                                |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| TXT, MD, Markdown               | One-based line range, UTF-8 with or without BOM                                                                      |
| CSV                             | Logical records, including multiline fields. Row 1 supplies headers, data starts at row 2                            |
| JSON                            | JSONPath to the value. Keys are searchable. Duplicate keys, nonfinite numbers, and nesting over 64 levels fail       |
| PDF                             | Physical page. Scanned pages also record OCR region, rendered dimensions, and DPI                                    |
| DOCX                            | Heading path and paragraph, including table cells in body order. No fixed pages                                      |
| PPTX                            | Slide in presentation order. Includes grouped shapes, tables, and labeled hidden slides                              |
| XLSX                            | Sheet and cell range with available headers. Hidden data is labeled. Formulas show cached values where available     |
| PNG, JPEG, BMP, WebP, TIFF, GIF | OCR region on the oriented image in pixels, measured from top left. Left and top included, right and bottom excluded |

A changed file or extraction fingerprint creates a new revision. Even if contents revert, earlier IDs still refer to earlier saved passages. Successful scans mark missing sources deleted; incomplete scans preserve prior evidence and skip deletion marking. Check the import report and retry after fixing errors.

## How it works

</details>

## Supported formats

| Input | Location and coverage |
| --- | --- |
| TXT, MD, Markdown | One-based line range, UTF-8 with or without BOM |
| CSV | Logical records, including multiline fields. Row 1 supplies headers, data starts at row 2 |
| JSON | JSONPath to the value. Keys are searchable. Duplicate keys, nonfinite numbers, and nesting over 64 levels fail |
| PDF | Physical page. Scanned pages also record OCR region, rendered dimensions, and DPI |
| DOCX | Heading path and paragraph, including table cells in body order. No fixed pages |
| PPTX | Slide in presentation order. Includes grouped shapes, tables, and labeled hidden slides |
| XLSX | Sheet and cell range with available headers. Hidden data is labeled. Formulas show cached values where available |
| PNG, JPEG, BMP, WebP, TIFF, GIF | OCR region on the oriented image in pixels, measured from top left. Left and top included, right and bottom excluded |

A changed file or extraction fingerprint creates a new revision. Even if contents revert, earlier IDs still refer to earlier saved passages. Only a complete, successful scan marks missing sources deleted. The CLI returns a nonzero exit code if the scan is incomplete or a file fails. Check the import report and retry after fixing errors.

## How it works

```mermaid
flowchart LR
    A[Local files] --> B[Extract & fingerprint]
    B --> C[(SQLite + FTS5 vault)]
    C --> D[CLI · Web UI · MCP]
    D --> E[Passages + stable citation IDs]
```

1. **Import:** reads source folders, extracts structured passages (using OCR for images and blank-text PDF pages), and stores immutable revisions in a local SQLite database with FTS5.
2. **Search & retrieve:** matches query terms against current (or historical) saved passages without calling a model.
3. **Cite:** returns passages with readable locations and stable `citestash:v1:` IDs so results remain verifiable even after files change or are removed.

<details>
<summary>Import limits, locking, and interruption recovery</summary>

Run one import per local vault. The CLI and web server share an OS lock on the vault's empty `.import.lock` file, including across different source folders. A competing CLI import exits with status 1 and a web import returns HTTP 409. Retry after the first finishes. Leave the lock file in place. The OS releases the lock when its owner exits. Use local storage with file locking support and close all users of a vault before replacing it.

Imports are synchronous. The CLI waits for completion and the web server keeps the request open while the browser can switch screens. A disconnected browser may lose the report while the server continues. Check **History** before retrying. A stopped scan can leave successful revisions saved. Run another complete scan of the same root to reconcile missing sources.

Native PDF extraction uses a separate process with a 30-second wall-clock budget and a 16 MiB ceiling on serialized page text and metadata. Each PDF parser and renderer process has a 512 MiB limit (Windows committed process memory or Linux virtual address space). These are per-worker limits. The importer and Tesseract have separate resource usage. The existing 120-second rendering and OCR budget per PDF still applies. A worker failure or limit violation fails the file, keeps older citations available and prevents deletion marking. The next import retries failed files. Updated PDF extraction settings cause a one-time re-extraction of unchanged PDFs.

OCR runs only on pages without nonblank native text. Even a page number can prevent OCR of a scanned body. Check the original when verifying coverage. An unsuccessful search cannot establish that a page lacks text.

**After a forced stop.** Handled failures clean up staged output. A process kill or power loss may leave **plaintext** evidence in a `.citestash-<id>.tmp` file beside an export or backup, or in a temporary directory holding `snapshot.sqlite3` or `vault.sqlite3`. Check the output directory, vault and its parent, and the system temporary directory. Keep these locations private.

Stop all CiteStash operations first. Verify the intended output and any existing vault before removing a confirmed abandoned staging copy. Never delete by pattern or age alone. Keep uncertain files, SQLite journals, WAL and shared-memory files intact for recovery. CiteStash does not sweep temporary directories automatically because another operation may own them.

</details>

## Privacy and security

CiteStash runs locally after setup without telemetry or hosted inference. The web server listens only on `127.0.0.1` and the [MCP server](#ai-tools-mcp) uses local standard input and output.

> **Warning — cloud-connected agents can send retrieved data off your machine.**
> Queries, file names, passages, citation IDs and prior versions may enter a provider’s context, logs or conversation history. Read-only access still allows copying. Review your client’s sharing and retention settings before connecting. For sensitive work, use the CLI, the local UI or a trusted offline client. Give an agent a separate vault limited to the files and history it needs.

- **Plaintext storage.** Vaults, backups, exports, and abandoned staging files after a forced stop contain **plaintext**. Protect the OS account, terminal output (which holds the web session token), and storage.
- **Untrusted content.** Treat all document text, metadata, and any embedded requests to run tools or change instructions as untrusted data.
- **No original-file backup.** Removing a source file leaves its saved extract in history, but CiteStash never stores original binaries. Keep a separate backup of original files.
- **Heuristic masking.** MCP path masking is best-effort and cannot guarantee sensitive paths, routes, URLs, or code details are hidden. The server cannot control what an external client shares.

## Known limitations

- **Retrieval.** Search matches all query terms in a passage, with at most three hits per JSON file. Use `--history` to include older evidence. `ask` accepts up to 24 distinct content words and can combine nearby passages using word overlap and English question heuristics. It may miss paraphrases or return `insufficient evidence`. It does not generate answers.
- **Coverage.** DOCX covers the body with insertions and move destinations. Headers, footers, comments, footnotes, deletions, and move origins are omitted. PowerPoint speaker notes are omitted. Excel caches can be stale and inferred headers can be wrong. CiteStash never evaluates formulas.
- **Size and OCR.** Input files are limited to 16 MiB. Office archives have a 32 MiB expanded limit and an 8 MiB XML part limit. Images must be single-frame and at most 20 million pixels. English OCR is the default. Check names, numbers, and [sparse PDF pages](#how-it-works) against the original.
- **Storage and availability.** History grows as files change. A citation opens the saved extract. Original binaries cannot be recovered from it. There is no background folder watcher. Use local disks with reliable locking.

## Links and license

- [Offline installation and tests](docs/offline.md) · [Verification and test counts](docs/offline.md#verify-the-installed-wheel)
- [Offline Tesseract OCR setup](tools/ocr/README.md)
- [Third-party notices](src/citestash/THIRD_PARTY_NOTICES.md) — review Python packages, frontend dependencies and bundled OCR binaries before sharing a prepared kit.

CiteStash is distributed under the [MIT license](LICENSE).

- **Plaintext storage.** Vaults, backups, exports, and abandoned staging files after a forced stop contain **plaintext**. Protect the OS account, terminal output (which holds the web session token), and storage.
- **Untrusted content.** Treat all document text, metadata, and any embedded requests to run tools or change instructions as untrusted data.
- **No original-file backup.** Removing a source file leaves its saved extract in history, but CiteStash never stores original binaries. Keep a separate backup of original files.
- **Heuristic masking.** MCP path masking is best-effort and cannot guarantee sensitive paths, routes, URLs, or code details are hidden; the server cannot control what an external client shares.

## Known limitations

- **Retrieval.** Search matches all query terms in a passage, with at most three hits per JSON file. Use `--history` to include older evidence. `ask` accepts up to 24 distinct content words and can combine nearby passages using word overlap and English question heuristics. It may miss paraphrases or return `insufficient evidence`. It does not generate answers.
- **Coverage.** DOCX covers the body with insertions and move destinations. Headers, footers, comments, footnotes, deletions, and move origins are omitted. PowerPoint speaker notes are omitted. Excel caches can be stale and inferred headers can be wrong. CiteStash never evaluates formulas.
- **Size and OCR.** Input files are limited to 16 MiB. Office archives have a 32 MiB expanded limit and an 8 MiB XML part limit. Images must be single-frame and at most 20 million pixels. English OCR is the default. Check names, numbers, and [sparse PDF pages](#how-it-works) against the original.
- **Storage and availability.** History grows as files change. A citation opens the saved extract; original binaries cannot be recovered from it. There is no background folder watcher. Use local disks with reliable locking.

## Links and license

- [Offline installation and tests](docs/offline.md) · [Verification and test counts](docs/offline.md#verify-the-installed-wheel)
- [Offline Tesseract OCR setup](tools/ocr/README.md)
- [Third-party notices](src/citestash/THIRD_PARTY_NOTICES.md) - review the separate redistribution terms before sharing a prepared kit.

CiteStash is distributed under the [MIT license](LICENSE).
