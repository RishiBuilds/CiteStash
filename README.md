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
