<div align="center">

# CiteStash

**Search your own files and see exactly where every result came from.**

A local-first evidence vault with a CLI, a glass-styled web UI and read-only access for AI agents.

[![CI](https://github.com/RishiBuilds/CiteStash/actions/workflows/ci.yml/badge.svg)](https://github.com/RishiBuilds/CiteStash/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/python-3.13%2B-3776AB.svg)](pyproject.toml)

[Quickstart](#quickstart) · [Screenshots](#screenshots) · [Usage](#usage) · [Formats](#supported-formats) · [Privacy](#privacy-and-security) · [Limitations](#known-limitations)

<img src="docs/media/demo.gif" alt="Import three Atlas files, search for Atlas, open the 12 April citation, edit Launch.md outside CiteStash, re-import and compare both dates in History" width="560">

<sub>Import, search, open a citation, edit the file, re-import and compare both versions.</sub>

</div>

## Why CiteStash

|                           |                                                                   |
| ------------------------- | ----------------------------------------------------------------- |
| **Extract once**          | Files are parsed into a local SQLite vault with FTS5 search.      |
| **Verify every result**   | Each hit has a readable location and a stable `citestash:v1:` ID. |
| **Keep history**          | New revisions never overwrite what an earlier citation points to. |
| **Work offline**          | No telemetry, hosted inference or LLM required after setup.       |
| **Connect agents safely** | A read-only stdio MCP server with size limits and path masking.   |

## Screenshots

The examples use synthetic files. A launch date changes from 12 April to 19 April, and the original citation still opens the earlier text.

| Search with citations                                                                                         | Read the saved passage                                                                              |
| ------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| <img src="docs/media/search.png" alt="Atlas search results, each with a citation" width="340">                | <img src="docs/media/passage.png" alt="Latest passage showing 19 April" width="340">                |
| **See what each import changed**                                                                              | **Compare versions**                                                                                |
| <img src="docs/media/import.png" alt="Import report showing one updated and two unchanged files" width="340"> | <img src="docs/media/history.png" alt="History view comparing Version 1 and Version 2" width="340"> |

<details>
<summary>Open an earlier citation</summary>
<br>
<img src="docs/media/earlier.png" alt="Earlier Version 1 passage showing 12 April" width="480">

In History, **Version 1 → View passages** still opens the 12 April extract.

</details>

## Quickstart

Use a trusted checkout of this repository. The PowerShell commands below assume 64-bit Windows, CPython 3.13.7 (with pip, venv and SQLite 3.44+ with FTS5), Node 24.16.0 and npm 11.1.0. Install dependencies while connected.

Node is only needed for the web UI. For CLI and MCP only, skip `Push-Location` through `Pop-Location`.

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

Expect `citestash 0.1.0.dev0`. On Linux, use Python 3.13+ and the executables in `.venv/bin`. For images and scanned PDFs, [install Tesseract and language data](tools/ocr/README.md) before importing.

### Try one file

This creates a temporary folder and a separate vault using synthetic data. No OCR needed.

```powershell
$demo = Join-Path $env:TEMP ("citestash-" + [guid]::NewGuid().ToString("N"))
$notes = (New-Item -ItemType Directory -Path "$demo\Atlas").FullName
$vault = Join-Path $demo "vault"
Set-Content "$notes\Launch.md" "The Atlas launch is scheduled for 12 April at North Pier." -Encoding utf8
& $cs import $notes --vault $vault
& $cs search "Atlas" --vault $vault
& $cs ask "When is the Atlas launch?" --vault $vault
```

You should see `added=1`, then a citation for `Atlas/Launch.md · v1 · line 1`. Run the import again and it reports `unchanged=1`.

<details>
<summary>Keep a persistent vault</summary>

The demo folder is temporary. For real use, choose a private vault folder outside all source folders and pass it with `--vault`, or omit the flag everywhere to use the default:

- **Windows:** `%LOCALAPPDATA%\CiteStash\vault`
- **Linux:** `$XDG_DATA_HOME/citestash/vault` or `~/.local/share/citestash/vault`

Only import folders you intend to index. Each import scans once, so run it again to pick up changes.

</details>

## Usage

### Web UI

```powershell
& $cs serve --vault $vault --root $notes --port 0
```

1. Open the printed local URL.
2. Paste the private token into **Session token**.
3. Select **Unlock vault**.

| Screen              | What you can do                                                                                         |
| ------------------- | ------------------------------------------------------------------------------------------------------- |
| **Search**          | Find up to 50 current passages, open one and copy its citation and ID. Escape closes the reader.        |
| **Import**          | Import folders authorized with `--root` and review counts and failures.                                 |
| **History**         | Filter by status, choose **Versions**, then **View passages**, including for deleted or failed sources. |
| **Command palette** | Press `Ctrl+K` (`Cmd+K` on macOS) to search, navigate or switch theme.                                  |

Dark and light themes are included, and reduced-motion and reduced-transparency preferences are respected.

The token stays in memory only. Never put it in the address bar. Locking or refreshing clears browser access, and `Ctrl+C` stops the server and invalidates the token.

<details>
<summary>Web UI details</summary>

- Repeat `--root` for several folders, or omit it to disable browser imports.
- You can switch screens during a scan. Locking or refreshing discards the report without cancelling the scan.
- A failed first import may have no saved version.
- Rebuild and restart after changing the frontend. Without a UI build, only the API is available.
- The app and API share one origin, with no external fonts, analytics or Vite server. A fresh script nonce and default-deny Content Security Policy apply, and document text is rendered as plain text.

</details>

<details>
<summary>Local web API endpoints</summary>

The server binds only to `127.0.0.1` (port `0` picks a free port). Each `--root` must exist and be separate from the vault. Send `Authorization: Bearer <session-token>` with every request. Start with `GET /api/session` to get `csrf_token` and root IDs. Imports accept no filesystem paths, and a replaced folder needs new authorization.

| Method and path                           | Result                                                                                            |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `GET /api/session`                        | CSRF token, root names and opaque IDs                                                             |
| `POST /api/import/{root_id}`              | Completion, counts, up to 100 notices (failures first) and number omitted                         |
| `GET /api/search?q=Atlas`                 | Current cited excerpts. Add `history=true` for older and deleted evidence                         |
| `GET /api/passages/{citation_id}`         | Text, locator, version and status                                                                 |
| `GET /api/sources`                        | Source names and last version IDs. Filter by `state`: `present`, `failed`, `deleted` or `pending` |
| `GET /api/history/{version_id}`           | Revisions, newest first, with parser versions and first citation IDs where available              |
| `GET /api/versions/{version_id}/passages` | Cited excerpts in saved order                                                                     |

The bodyless import `POST` requires an `Origin` matching the printed URL and `X-CSRF-Token: <csrf_token>`. `Host` must match the listener, including port. Reads accept an absent or exact local `Origin`. Proxy headers and cross-site requests are rejected. Search, sources, history and version passages accept `limit` from 1 to 100. All except search also accept a zero-based `offset`.

Markup is escaped in JSON and decodes to the saved text, so treat it as untrusted. The API serves no source files, HTML previews, interactive docs or external assets.

</details>

### CLI

Stop the web server with `Ctrl+C`, then continue in the same PowerShell session.

```powershell
& $cs export "$demo\evidence.json" --vault $vault
& $cs export "$demo\history.jsonl" --history --vault $vault
& $cs backup "$demo\atlas.csbackup" --vault $vault
& $cs restore "$demo\atlas.csbackup" --vault "$demo\restored"
& $cs search "Atlas" --history --vault "$demo\restored"
```

The CLI returns a nonzero exit code if a scan is incomplete or a file fails.

<details>
<summary>Export details and record schema</summary>

Exports are **plaintext**. Choose an existing private folder outside the vault and imported folders. Export reads one vault snapshot, stages output beside the destination and publishes the finished file. Existing files need `--overwrite`. Linked files and folders are rejected.

By default, only the current version of each present file is exported. `--history` adds earlier revisions and evidence from deleted or failed sources. Files without passages add no records.

JSON is the default unless the name ends in `.jsonl`. Override with `--format json` or `--format jsonl`. JSON is an object with `format_version: 1` and a `passages` array. JSONL has one UTF-8 passage per line and is empty when there are none.

Records are ordered by root path, source path key, version number and zero-based ordinal. Each contains `format_version`, `citation_id`, `citation`, `locator`, `text`, `method`, `root` (alias), `root_id`, `source_path` (relative), `sha256`, `version`, `version_id`, `passage_id`, `ordinal`, `status` and `is_current`. `status` is the source state at export time. `is_current` marks its last saved revision, even if the source was later deleted or failed.

</details>

<details>
<summary>Backup and restore details</summary>

**Backup.** Choose an existing private folder outside the vault and imported folders, with room for two copies of the database. The backup is **plaintext** and holds registered paths, text, history, citation IDs and the search index. Original files are not included, so back them up separately.

Backup uses SQLite's online backup API, checks versions, integrity, foreign keys and the full-text index, then rereads the staged file to verify its manifest and checksum. Existing files need `--overwrite`. Linked destinations are rejected. A handled failure removes temporary output and keeps the previous backup.

Format 1 is one LF-terminated JSON line (`format_version`, `schema_version`, `sha256`) followed by a SQLite database. SHA-256 covers exactly those database bytes. It detects accidental corruption, not origin.

**Restore.** Use a new or empty folder with an existing parent, outside imported folders and other vaults. Omit `--vault` to create `atlas.restored` beside the backup. Linked paths and `..` are rejected. Compare citation IDs with your original search.

To replace a vault, close its clients and add `--overwrite`. The destination must use SQLite's `DELETE` journal mode with no journal or WAL files. The new database is staged and checked before replacing the old one. Keep your own backup of the old contents.

Restore accepts format 1, schema 3, a manifest up to 4 KiB and a database up to 16 GiB, and needs temporary space for two copies. It checks checksum, page layout, integrity, schema, foreign keys, citations and index, then rebuilds into a fresh local schema. This cannot show who supplied the evidence or whether it is true.

Restore keeps recorded source states without reading original folders. Machine-specific device and inode bindings are dropped. Import the original folder again to rebind it. That first scan must see all previously present files to set a new baseline.

</details>

### AI tools (MCP)

Configure your MCP client to run this command, using absolute paths for both the executable and vault:

```text
citestash mcp --vault DIRECTORY
```

It uses the official Python SDK over stdio, opens no network port, keeps stdout for protocol messages and changes no client configuration. Omit `--vault` to use the default.

| Tool            | Inputs                                    | Returns                                                          |
| --------------- | ----------------------------------------- | ---------------------------------------------------------------- |
| `search`        | `query`, optional `limit` (default 5)     | Current matching excerpts                                        |
| `retrieve`      | `question`                                | Up to three related passages, or `insufficient evidence`         |
| `fetch_passage` | `citation_id`, optional `offset`          | A saved passage, including history, with status and current flag |
| `list_sources`  | Optional `limit` (default 10), `after_id` | Present files, each citing its first current passage             |

<details>
<summary>MCP limits, pagination and path masking</summary>

Each item includes `citation_id` and `citation`. Search first and cite every passage used.

Queries and questions allow 2,048 characters. Search and source listing return up to 10 items. Results are capped at 32 KiB including text and structured content, so excerpts and labels may be shortened. Pass `next_after_id` as `after_id` for more sources. Pass `citation_id` with `next_offset` as `offset` to continue a passage.

Absolute vault and root metadata are omitted. Each item has `altered` and `masked_fields`. When a local path becomes `[path]`, `altered` is `true` and the affected fields are listed. Do not quote masked fields as verbatim. Every page of a masked passage carries the flag, and offsets refer to the masked text. A literal `[path]` does not set it. Clipping and pagination are separate from masking. The vault keeps the original text and ID.

Masking covers Windows drive paths, UNC paths and common folders such as `/home/` and `/Users/`. It preserves URLs, HTTP targets, routes such as `/api/users`, Markdown code and common quoted code literals. It is a heuristic, so code or URLs can still contain sensitive details.

</details>

## Supported formats

| Input                           | Citation location and coverage                                                                                 |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| TXT, MD, Markdown               | Line range (from 1), UTF-8 with or without BOM                                                                 |
| CSV                             | Logical records, including multiline fields. Row 1 is the header                                               |
| JSON                            | JSONPath to the value, with searchable keys. Duplicate keys, nonfinite numbers and nesting over 64 levels fail |
| PDF                             | Physical page. Scans add OCR region, rendered size and DPI                                                     |
| DOCX                            | Heading path and paragraph, including table cells. No page numbers                                             |
| PPTX                            | Slide in presentation order, including groups, tables and labelled hidden slides                               |
| XLSX                            | Sheet and cell range with available headers. Hidden data is labelled. Formulas show cached values              |
| PNG, JPEG, BMP, WebP, TIFF, GIF | OCR pixel region on the oriented image, from top left (left and top included, right and bottom excluded)       |

A changed file or extraction fingerprint creates a new revision. Earlier IDs keep pointing to earlier passages, even if contents revert. Only a complete, successful scan marks missing sources as deleted.

## How it works

```mermaid
flowchart LR
    A[Local files] --> B[Extract and fingerprint]
    B --> C[(SQLite + FTS5 vault)]
    C --> D[CLI, Web UI, MCP]
    D --> E[Passages with citation IDs]
```

1. **Import** reads your folders, extracts passages (with OCR for images and blank PDF pages) and stores immutable revisions.
2. **Search and retrieve** match your words against saved passages without a model.
3. **Cite** returns each passage with a readable location and a stable ID.

<details>
<summary>Import limits, locking and interruption recovery</summary>

Run one import per vault. The CLI and web server share an OS lock on the empty `.import.lock` file. A competing CLI import exits with status 1 and a web import returns HTTP 409. Retry afterwards and leave the lock file in place. Use local storage with file locking, and close all users of a vault before replacing it.

Imports are synchronous. A disconnected browser may lose the report while the server continues, so check **History** before retrying. A stopped scan can leave some revisions saved. Run a complete scan of the same folder to reconcile.

Native PDF extraction runs in a separate process with a 30-second limit and a 16 MiB ceiling on serialized text and metadata. Each parser and renderer process has a 512 MiB limit (Windows committed memory or Linux virtual address space). The importer and Tesseract are separate. Rendering and OCR have a 120-second budget per PDF. A failure or exceeded limit fails that file, keeps older citations and prevents deletion marking. The next import retries it. Updated PDF settings cause a one-time re-extraction.

OCR runs only on pages without nonblank native text. Even a page number can prevent OCR of a scanned body, so check the original. No search result does not prove a page has no text.

**After a forced stop.** A kill or power loss may leave **plaintext** in a `.citestash-<id>.tmp` file beside an export or backup, or in a temporary folder holding `snapshot.sqlite3` or `vault.sqlite3`. Check the output folder, the vault and its parent, and the system temp folder, and keep them private.

Stop all CiteStash operations first. Verify the intended output and existing vault before removing a confirmed abandoned copy. Never delete by pattern or age alone. Keep uncertain files and SQLite journal, WAL and shared-memory files. CiteStash does not sweep temporary folders because another operation may own them.

</details>

## Privacy and security

CiteStash runs locally after setup, without telemetry or hosted inference. The web server listens only on `127.0.0.1`, and MCP uses local standard input and output.

> [!WARNING]
> **Cloud-connected agents can send retrieved data off your machine.** Queries, file names, passages, citation IDs and earlier versions may enter a provider's context, logs or history. Read-only access still allows copying. Review your client's sharing and retention settings first. For sensitive work, use the CLI, the local UI or a trusted offline client, and give agents a separate vault with only what they need.

- **Plaintext storage:** vaults, backups, exports and leftover staging files are unencrypted. Protect your OS account, storage and terminal output, which shows the session token.
- **Untrusted content:** treat document text, metadata and any embedded instructions as data only.
- **No original-file backup:** saved extracts remain after a file is removed, but originals are never stored.
- **Best-effort masking:** MCP masking cannot guarantee that sensitive details are hidden, or control what a client shares.

## Known limitations

- **Retrieval:** search requires all terms in one passage, with at most three hits per JSON file. Use `--history` for older evidence. `ask` accepts up to 24 distinct content words and may combine nearby passages using word overlap and English question heuristics. It can miss paraphrases and does not generate answers.
- **Coverage:** DOCX includes body text, insertions and move destinations, but not headers, footers, comments, footnotes, deletions or move origins. PowerPoint speaker notes are omitted. Excel caches can be stale, inferred headers can be wrong and formulas are never evaluated.
- **Size and OCR:** files up to 16 MiB. Office archives up to 32 MiB expanded, 8 MiB per XML part. Images must be single-frame, up to 20 million pixels. English OCR is the default. Check names, numbers and [sparse PDF pages](#how-it-works) against the original.
- **Storage:** history grows as files change, originals cannot be rebuilt from extracts, and there is no folder watcher. Use local disks with reliable locking.

## More

- [Offline installation and tests](docs/offline.md) ([verification and test counts](docs/offline.md#verify-the-installed-wheel))
- [Offline Tesseract OCR setup](tools/ocr/README.md)
- [Third-party notices](src/citestash/THIRD_PARTY_NOTICES.md): review these before sharing a prepared offline kit.

## License

[MIT](LICENSE)

<div align="center">
<sub>Built by ✦ RISHI</sub>
</div>
