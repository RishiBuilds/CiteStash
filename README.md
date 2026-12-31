# CiteStash

**A local-first knowledge vault that gives AI agents cited evidence from your files.**

For standalone images and scanned PDF pages, follow the [offline Tesseract setup](tools/ocr/README.md).

## Why CiteStash?

AI agents often re-read the same files for every task, and their answers can be hard to verify.

CiteStash aims to fix both:

- **Extract once, reuse often.** Files are parsed once and indexed, not reprocessed for every query.
- **Local-first.** Your files and index stay on your machine.
- **Evidence, not just answers.** Every retrieved passage points back to its source.
- **Agent-agnostic.** Any agent should be able to query the vault.

## How It Works

```mermaid
flowchart LR
    A[Your files] --> B[Extract] --> C[(Local index)]
    D[AI agent] -->|query| C
    C -->|passages + citations| D
```

1. **Ingest:** parse local files into structured, searchable chunks.
2. **Index:** store the chunks and their source locations on your machine.
3. **Retrieve:** return relevant passages with citations to the agent.

## Export cited evidence

```sh
citestash export evidence.json
citestash export evidence.jsonl --history
citestash export records.data --format jsonl --vault ./vault --overwrite
```

Exports contain plaintext. Choose an existing private output directory outside
the vault and every imported folder. The command reads one vault snapshot,
stages output beside its destination and publishes the completed file.
Existing files require `--overwrite`. Linked files and directories are rejected.

By default only the current version of each present file is exported.
`--history` also includes earlier revisions and saved evidence from deleted
or failed sources. Files without passages contribute no records.

The default format is JSON, except for filenames ending in `.jsonl`.
Use `--format json` or `--format jsonl` to override the extension. JSON is
an object with `format_version: 1` and a `passages` array. JSONL has one
UTF-8 passage object per line and is empty for zero passages.

Both formats use identical records, ordered by registered root path, source
path key, version number and zero-based passage ordinal. Each record contains
`format_version`, `citation_id`, `citation`, `locator`, `text`, `method`,
`root` (alias), `root_id`, `source_path` (relative to that root), `sha256`,
`version`, `version_id`, `passage_id`, `ordinal`, `status` and `is_current`.
Status describes the source at export time. The current flag identifies its
last saved revision, even if the source was subsequently deleted or failed.
