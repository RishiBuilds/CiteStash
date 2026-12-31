import json
import secrets
import socket
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from uuid import UUID

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .ingestion import failure_reason, import_folder, local_directory, validate_root
from .scans import FileCounts, _identity
from .search import fetch_passage, search
from .vault import VaultError, open_vault

HOST = "127.0.0.1"


class _JSON(JSONResponse):
    def render(self, content) -> bytes:
        return (
            super()
            .render(content)
            .replace(b"<", b"\\u003c")
            .replace(b">", b"\\u003e")
            .replace(b"&", b"\\u0026")
        )


def _deny(status: int, message: str):
    return _JSON({"detail": message}, status_code=status)


def _matches(request: Request, name: str, expected: str) -> bool:
    values = request.headers.getlist(name)
    return len(values) == 1 and secrets.compare_digest(
        values[0].encode("latin1"), expected.encode("ascii")
    )


def _guard(request: Request, authority: str, session: str, csrf: str):
    if request.headers.getlist("host") != [authority]:
        return _deny(400, "Invalid Host")
    if any(k == "forwarded" or k.startswith("x-forwarded-") for k in request.headers):
        return _deny(400, "Proxy headers are unsupported")
    if request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"], ["none"]):
        return _deny(403, "Cross-site request denied")
    origins = request.headers.getlist("origin")
    write = request.method not in ("GET", "HEAD")
    if (write or origins) and origins != ["http://" + authority]:
        return _deny(403, "Invalid Origin")
    if not _matches(request, "authorization", "Bearer " + session):
        return _deny(401, "Session required")
    if write and not _matches(request, "x-csrf-token", csrf):
        return _deny(403, "Invalid CSRF token")
    if write and request.scope["query_string"]:
        return _deny(400, "Unexpected query parameters")
    if "transfer-encoding" in request.headers or request.headers.getlist(
        "content-length"
    ) not in ([], ["0"]):
        return _deny(400, "Request bodies are unsupported")
    path = request.scope["path"]
    if ".." in path.split("/") or "\\" in path:
        return _deny(400, "Invalid path")
    return None


def _version_history(db, version_id, limit, offset):
    db.row_factory = sqlite3.Row
    rows = db.execute(
        """
        SELECT v.id AS version_id, v.sequence AS version, v.imported_at,
               v.reason, v.byte_count, v.sha256, s.state, s.relative_path AS source,
               r.alias AS root, v.id=s.current_version_id AS is_current,
               json_extract(v.manifest,'$.parsers') AS parsers, p.id AS passage_id
        FROM versions v JOIN sources s ON s.id=v.source_id
        JOIN roots r ON r.id=s.root_id
        LEFT JOIN passages p ON p.version_id=v.id AND p.ordinal=0
        WHERE s.id=(SELECT source_id FROM versions WHERE id=?)
        ORDER BY v.sequence DESC LIMIT ? OFFSET ?
    """,
        (str(version_id), limit, offset),
    )
    items = []
    for row in rows:
        item = dict(row)
        item["sha256"] = item["sha256"].hex()
        item["is_current"] = bool(item["is_current"])
        item["parsers"] = json.loads(item["parsers"] or "{}")
        pid = item.pop("passage_id")
        item["citation_id"] = f"citestash:v1:{row['version_id']}:{pid}" if pid else None
        items.append(item)
    if not items and not offset:
        raise HTTPException(404, "Unknown version")
    return items


def create_app(vault: Path, roots: list[Path], port: int, session: str) -> FastAPI:
    if not session or not session.isascii() or not 1 <= port <= 65535:
        raise ValueError("Invalid API session or port")
    vault = local_directory(vault, existing=False)
    authorized = {}
    for folder in roots:
        root = validate_root(folder, vault)
        if any(
            root.is_relative_to(other) or other.is_relative_to(root)
            for other, _ in authorized.values()
        ):
            raise ValueError("Overlapping import roots")
        authorized[secrets.token_urlsafe(18)] = (root, _identity(root))
    csrf = secrets.token_urlsafe(32)
    importing = Lock()
    app = FastAPI(
        openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False
    )

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        response = _guard(request, f"{HOST}:{port}", session, csrf)
        if response is None:
            response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Resource-Policy": "same-origin",
            }
        )
        return response

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValueError)
    async def invalid(_request, _exc):
        return _deny(400, "Invalid request")

    @app.exception_handler(VaultError)
    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(OSError)
    async def unavailable(_request, _exc):
        return _deny(409, "Vault or import folder unavailable")

    @app.get("/api/session")
    def session_info():
        return _JSON(
            {
                "csrf_token": csrf,
                "roots": [
                    {"id": key, "name": root.name}
                    for key, (root, _) in authorized.items()
                ],
            }
        )

    @app.post("/api/import/{root_id}")
    def ingest(root_id: str):
        if root_id not in authorized:
            raise HTTPException(404, "Unknown import root")
        if not importing.acquire(blocking=False):
            raise HTTPException(409, "Import already running")
        try:
            root, identity = authorized[root_id]
            if _identity(root) != identity:
                raise HTTPException(409, "Import root changed")
            notices = []

            def report(status, relative, reason):
                if len(notices) < 100:
                    if isinstance(reason, Exception):
                        reason = failure_reason(reason)
                    notices.append(
                        {"status": status, "source": relative, "reason": reason[:512]}
                    )

            result = import_folder(root, vault, report=report, progress=FileCounts())
            return _JSON(
                {
                    "complete": result.complete,
                    "counts": asdict(result.counts),
                    "notices": notices,
                }
            )
        finally:
            importing.release()

    @app.get("/api/search")
    def find(
        q: str = Query(min_length=1, max_length=2048),
        limit: int = Query(10, ge=1, le=100),
        history: bool = False,
    ):
        with open_vault(vault, read_only=True) as db:
            return _JSON(search(db, q, limit=limit, history=history))

    @app.get("/api/passages/{citation_id}")
    def passage(citation_id: str):
        with open_vault(vault, read_only=True) as db:
            item = fetch_passage(db, citation_id)
        if item is None:
            raise HTTPException(404, "Unknown citation")
        return _JSON(item)

    @app.get("/api/sources")
    def sources(
        limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=2**31 - 1)
    ):
        with open_vault(vault, read_only=True) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                """
                SELECT r.alias AS root,s.relative_path AS source,s.state,s.current_version_id AS version_id
                FROM sources s JOIN roots r ON s.root_id=r.id
                ORDER BY s.id LIMIT ? OFFSET ?
            """,
                (limit, offset),
            )
            return _JSON([dict(row) for row in rows])

    @app.get("/api/history/{version_id}")
    def history(
        version_id: UUID,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**31 - 1),
    ):
        with open_vault(vault, read_only=True) as db:
            return _JSON(_version_history(db, version_id, limit, offset))

    return app


def serve(vault: Path, roots: list[Path], port: int):
    if not 0 <= port <= 65535:
        raise ValueError("Port must be between 0 and 65535")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((HOST, port))
        listener.listen()
        port = listener.getsockname()[1]
        session = secrets.token_urlsafe(32)
        app = create_app(vault, roots, port, session)
        config = uvicorn.Config(
            app,
            host=HOST,
            port=port,
            workers=1,
            proxy_headers=False,
            ws="none",
            access_log=False,
            server_header=False,
        )
        print(f"http://{HOST}:{port}", file=sys.stderr)
        print(f"Session token: {session}", file=sys.stderr, flush=True)
        uvicorn.Server(config).run(sockets=[listener])
