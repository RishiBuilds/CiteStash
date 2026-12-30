BEGIN IMMEDIATE;
PRAGMA application_id = 0x43535453;
PRAGMA user_version = 1;

CREATE TABLE roots (
    id INTEGER PRIMARY KEY,
    canonical_path TEXT NOT NULL UNIQUE,
    alias TEXT NOT NULL,
    last_complete_scan_id INTEGER,
    FOREIGN KEY (id, last_complete_scan_id) REFERENCES scans(root_id, id)
) STRICT;

CREATE TABLE scans (
    id INTEGER PRIMARY KEY,
    root_id INTEGER NOT NULL REFERENCES roots(id),
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended_at TEXT,
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'complete', 'incomplete')),
    counters TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(counters) AND json_type(counters) = 'object'),
    UNIQUE (root_id, id)
) STRICT;

CREATE TABLE sources (
    id INTEGER PRIMARY KEY,
    root_id INTEGER NOT NULL REFERENCES roots(id),
    relative_path TEXT NOT NULL,
    path_key TEXT NOT NULL,
    current_version_id TEXT,
    last_seen_scan_id INTEGER,
    state TEXT NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'present', 'failed', 'deleted')),
    deleted_at TEXT,
    CHECK ((state = 'deleted') = (deleted_at IS NOT NULL)),
    CHECK (state <> 'present' OR current_version_id IS NOT NULL),
    UNIQUE (root_id, path_key),
    FOREIGN KEY (root_id, last_seen_scan_id) REFERENCES scans(root_id, id),
    FOREIGN KEY (id, current_version_id) REFERENCES versions(source_id, id)
) STRICT;

CREATE TABLE versions (
    id TEXT PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id),
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    sha256 BLOB NOT NULL CHECK (length(sha256) = 32),
    byte_count INTEGER NOT NULL CHECK (byte_count >= 0),
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    fingerprint BLOB NOT NULL CHECK (length(fingerprint) = 32),
    manifest TEXT NOT NULL CHECK (json_valid(manifest) AND json_type(manifest) = 'object'),
    reason TEXT NOT NULL CHECK (reason IN ('initial', 'changed', 're-extraction')),
    UNIQUE (source_id, sequence),
    UNIQUE (source_id, id)
) STRICT;

CREATE TABLE passages (
    row_id INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    version_id TEXT NOT NULL REFERENCES versions(id),
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    body TEXT NOT NULL,
    locator TEXT NOT NULL CHECK (json_valid(locator) AND json_type(locator) = 'object'),
    method TEXT NOT NULL,
    confidence REAL,
    UNIQUE (version_id, ordinal)
) STRICT;

CREATE VIRTUAL TABLE passage_fts USING fts5(
    body, content='passages', content_rowid='row_id'
);

CREATE TRIGGER index_passage AFTER INSERT ON passages BEGIN
    INSERT INTO passage_fts(rowid, body) VALUES (new.row_id, new.body);
END;

CREATE TRIGGER versions_no_update BEFORE UPDATE ON versions BEGIN
    SELECT RAISE(ABORT, 'versions are immutable');
END;
CREATE TRIGGER versions_no_delete BEFORE DELETE ON versions BEGIN
    SELECT RAISE(ABORT, 'versions are immutable');
END;
CREATE TRIGGER passages_no_update BEFORE UPDATE ON passages BEGIN
    SELECT RAISE(ABORT, 'passages are immutable');
END;
CREATE TRIGGER passages_no_delete BEFORE DELETE ON passages BEGIN
    SELECT RAISE(ABORT, 'passages are immutable');
END;

CREATE TABLE import_errors (
    id INTEGER PRIMARY KEY,
    scan_id INTEGER NOT NULL REFERENCES scans(id),
    relative_path TEXT NOT NULL,
    stage TEXT NOT NULL,
    code TEXT NOT NULL,
    diagnostic TEXT NOT NULL CHECK (length(diagnostic) <= 512)
) STRICT;
COMMIT;
