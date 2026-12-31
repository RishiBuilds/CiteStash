import json
import subprocess
import sys
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient

from citestash.vault import open_vault
from citestash.web import create_app

HOST = "127.0.0.1:8765"
ORIGIN = "http://" + HOST
AUTH = {"Authorization": "Bearer synthetic-session"}
MARKUP = '<script>alert("quartz")</script><img src=x onerror=alert(1)> & end'


class WebTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.note = self.root / "notes.md"
        self.note.write_bytes(MARKUP.encode())
        self.vault = self.base / "private vault"
        app = create_app(self.vault, [self.root], 8765, "synthetic-session")
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        info = self.client.get("/api/session", headers=AUTH).json()
        self.assertEqual(info["roots"][0]["name"], "Research")
        self.assertNotIn(str(self.base), str(info))
        self.path = "/api/import/" + info["roots"][0]["id"]
        self.write = {**AUTH, "Origin": ORIGIN, "X-CSRF-Token": info["csrf_token"]}

    def get(self, path):
        result = self.client.get(path, headers=AUTH)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["content-type"], "application/json")
        self.assertEqual(result.headers["x-content-type-options"], "nosniff")
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertIn("default-src 'none'", result.headers["content-security-policy"])
        self.assertNotIn("<", result.text)
        self.assertNotIn(str(self.base), str(result.json()))
        return result.json()

    def ingest(self):
        result = self.client.post(self.path, headers=self.write)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_import_search_passage_history_and_deletion(self):
        self.assertEqual(self.ingest()["counts"]["added"], 1)
        self.assertEqual(self.ingest()["counts"]["unchanged"], 1)
        self.assertEqual(self.note.read_bytes(), MARKUP.encode())
        hit = self.get("/api/search?q=quartz")[0]
        self.assertEqual(hit["excerpt"], MARKUP)
        self.assertIn("line 1", hit["citation"])
        path = "/api/passages/" + hit["citation_id"]
        self.assertEqual(self.get(path)["body"], MARKUP)
        self.note.write_bytes(b"second revision")
        self.assertEqual(self.ingest()["counts"]["updated"], 1)
        self.assertEqual(self.get("/api/search?q=quartz"), [])
        self.assertFalse(self.get(path)["is_current"])
        versions = self.get("/api/history/" + hit["version_id"])
        self.assertEqual([v["version"] for v in versions], [2, 1])
        self.assertTrue(versions[0]["is_current"])
        self.assertTrue(versions[0]["parsers"])
        self.assertEqual(versions[1]["citation_id"], hit["citation_id"])
        self.assertEqual(
            self.get("/api/sources")[0]["version_id"], versions[0]["version_id"]
        )
        self.note.unlink()
        self.assertEqual(self.ingest()["counts"]["deleted"], 1)
        database = self.vault / "vault.sqlite3"
        before = database.read_bytes(), database.stat().st_mtime_ns
        self.assertEqual(self.get("/api/sources")[0]["state"], "deleted")
        self.assertEqual(self.get("/api/sources?state=present"), [])
        self.assertEqual(len(self.get("/api/sources?state=deleted")), 1)
        passages = "/api/versions/" + hit["version_id"] + "/passages"
        self.assertEqual(self.client.get(passages).status_code, 401)
        self.assertEqual(
            self.get(passages + "?limit=1")[0]["citation_id"], hit["citation_id"]
        )
        self.assertEqual(self.get(passages + "?offset=1"), [])
        self.assertEqual(self.get(path)["body"], MARKUP)
        self.assertEqual(
            self.get("/api/search?q=quartz&history=true")[0]["citation_id"],
            hit["citation_id"],
        )
        self.assertEqual(before, (database.read_bytes(), database.stat().st_mtime_ns))

    def test_host_origin_proxy_and_fetch_metadata(self):
        for headers in [
            [("Host", "localhost:8765")],
            [("Host", "127.0.0.1")],
            [("Host", "127.0.0.1:8766")],
            [("Host", "host.invalid")],
            [("Host", HOST), ("Host", HOST)],
            [("Origin", "null")],
            [("Origin", "https://" + HOST)],
            [("Origin", "http://127.0.0.1:8766")],
            [("Origin", ORIGIN + ".invalid")],
            [("Origin", ORIGIN), ("Origin", ORIGIN)],
            [("X-Forwarded-Host", HOST)],
            [("Forwarded", "host=" + HOST)],
            [("X-Forwarded-For", "127.0.0.1")],
            [("Sec-Fetch-Site", "cross-site")],
        ]:
            with self.subTest(headers=headers):
                response = self.client.get(
                    "/api/session", headers=[*AUTH.items(), *headers]
                )
                self.assertIn(response.status_code, (400, 403))
                self.assertNotIn("csrf_token", response.text)
                self.assertNotIn("access-control-allow-origin", response.headers)
        self.assertEqual(
            self.client.get(
                "/api/session", headers={**AUTH, "Origin": ORIGIN}
            ).status_code,
            200,
        )
        self.assertFalse(self.vault.exists())

    def test_session_csrf_and_cross_site_writes(self):
        self.assertEqual(self.client.get("/api/session").status_code, 401)
        self.assertEqual(
            self.client.get("/api/session?token=synthetic-session").status_code, 401
        )
        for headers in [
            {},
            AUTH,
            {**AUTH, "Origin": ORIGIN},
            {**self.write, "X-CSRF-Token": "wrong"},
            {**self.write, "Origin": "null"},
            {**self.write, "Origin": "https://evil.invalid"},
            {**self.write, "Sec-Fetch-Site": "same-site"},
            {**self.write, "Host": "localhost:8765"},
            {**self.write, "Authorization": "Bearer wrong"},
            {k: v for k, v in self.write.items() if k != "Origin"},
            [*self.write.items(), ("Origin", ORIGIN)],
            [*self.write.items(), ("X-CSRF-Token", self.write["X-CSRF-Token"])],
            [*self.write.items(), *AUTH.items()],
        ]:
            self.assertIn(
                self.client.post(self.path, headers=headers).status_code,
                (400, 401, 403),
            )
        preflight = self.client.options(
            self.path,
            headers={
                "Origin": "https://evil.invalid",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(preflight.status_code, 403)
        self.assertNotIn("access-control-allow-origin", preflight.headers)
        self.assertFalse(self.vault.exists())
        self.assertTrue(self.ingest()["complete"])

    def test_authorized_root_and_no_arbitrary_paths(self):
        self.assertEqual(
            self.client.post(
                self.path + "?folder=other", headers=self.write
            ).status_code,
            400,
        )
        for endpoint in [
            "/api/import/other",
            "/api/import/%2e%2e%2fsecret",
            "/api/import/C:%5csecret",
        ]:
            self.assertIn(
                self.client.post(endpoint, headers=self.write).status_code, (400, 404)
            )
        self.assertEqual(
            self.client.post(
                self.path, headers=self.write, json={"folder": "../other"}
            ).status_code,
            400,
        )
        self.assertEqual(self.client.get(self.path, headers=AUTH).status_code, 405)
        with self.assertRaises(ValueError):
            create_app(self.root / "vault", [self.root], 8765, "test")
        with self.assertRaises(ValueError):
            create_app(self.vault, [self.root / ".."], 8765, "test")
        self.root.rename(self.base / "original")
        self.root.mkdir()
        (self.root / "other.txt").write_bytes(b"unapproved")
        self.assertEqual(
            self.client.post(self.path, headers=self.write).status_code, 409
        )
        self.assertFalse(self.vault.exists())

    def test_safe_errors_and_disabled_docs(self):
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(self.client.get(path, headers=AUTH).status_code, 404)
        self.assertEqual(self.client.get("/api/sources", headers=AUTH).status_code, 409)
        self.assertFalse(self.vault.exists())
        (self.root / "broken.txt").write_bytes(b"\xff")
        with self.assertLogs("citestash.revisions", level="WARNING"):
            status = self.ingest()
        self.assertFalse(status["complete"])
        self.assertEqual(status["counts"]["failed"], 1)
        self.assertEqual(status["notices"][0]["reason"], "invalid UTF-8")
        for path in [
            "/api/search?q=x&limit=101",
            "/api/search?q=%20",
            "/api/history/bad",
            "/api/versions/bad/passages",
            "/api/sources?state=invalid",
            "/api/passages/invalid",
        ]:
            self.assertEqual(self.client.get(path, headers=AUTH).status_code, 400)
        self.assertEqual(
            self.client.get(
                f"/api/passages/citestash:v1:{uuid4()}:{uuid4()}", headers=AUTH
            ).status_code,
            404,
        )

    def test_live_cli_blocks_web_and_second_cli_until_forced_exit(self):
        self.ingest()
        hit = self.get("/api/search?q=quartz")[0]
        self.note.unlink()
        script = """
import sys
from pathlib import Path
from citestash import scans
from citestash.cli import main
original = scans._files
def paused(root):
    Path("ready").touch()
    sys.stdin.read()
    yield from original(root)
scans._files = paused
raise SystemExit(main())
"""
        args = ["import", str(self.root), "--vault", str(self.vault)]
        with subprocess.Popen(
            [sys.executable, "-I", "-c", script, *args],
            cwd=self.base,
            stdin=subprocess.PIPE,
        ) as child:
            try:
                deadline = time.monotonic() + 20
                while not (self.base / "ready").exists():
                    self.assertIsNone(child.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.05)
                blocked = self.client.post(self.path, headers=self.write)
                self.assertEqual(blocked.status_code, 409)
                self.assertIn("Import already running", blocked.json()["detail"])
                other = self.base / "other"
                other.mkdir()
                result = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        "from citestash.cli import main; raise SystemExit(main())",
                        "import",
                        str(other),
                        "--vault",
                        str(self.vault),
                    ],
                    cwd=self.base,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=False,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn("Import already running", result.stderr)
                self.assertEqual(self.get("/api/search?q=quartz"), [hit])
                with open_vault(self.vault, read_only=True) as db:
                    self.assertEqual(
                        db.execute("SELECT status FROM scans ORDER BY id").fetchall(),
                        [("complete",), ("running",)],
                    )
            finally:
                child.kill()
                child.wait(timeout=10)
        self.assertEqual(self.get("/api/sources")[0]["state"], "present")
        self.assertEqual(self.ingest()["counts"]["deleted"], 1)
        self.assertEqual(
            self.get("/api/passages/" + hit["citation_id"])["body"], MARKUP
        )
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute("SELECT status FROM scans ORDER BY id").fetchall(),
                [("complete",), ("incomplete",), ("complete",)],
            )

    def test_real_cli_listener(self):
        child = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from citestash.cli import main; raise SystemExit(main())",
                "serve",
                "--port",
                "0",
                "--vault",
                self.vault,
                "--root",
                self.root,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            cwd=self.base,
            text=True,
        )
        try:
            url = child.stderr.readline().strip()
            self.assertRegex(url, r"^http://127\.0\.0\.1:\d+$")
            token = child.stderr.readline().strip().removeprefix("Session token: ")
            port = int(url.rsplit(":", 1)[1])
            with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
                conn.request(
                    "GET", "/api/session", headers={"Authorization": "Bearer " + token}
                )
                result = conn.getresponse()
                self.assertEqual(result.status, 200)
                info = json.loads(result.read())
                self.assertEqual(info["roots"][0]["name"], "Research")
                conn.request(
                    "POST",
                    "/api/import/" + info["roots"][0]["id"],
                    headers={
                        "Authorization": "Bearer " + token,
                        "Origin": url,
                        "X-CSRF-Token": info["csrf_token"],
                    },
                )
                result = conn.getresponse()
                self.assertEqual(result.status, 200)
                self.assertEqual(json.loads(result.read())["counts"]["added"], 1)
                conn.request(
                    "GET",
                    "/api/session",
                    headers={
                        "Host": "evil.invalid",
                        "Authorization": "Bearer " + token,
                    },
                )
                self.assertEqual(conn.getresponse().status, 400)
        finally:
            child.terminate()
            child.communicate(timeout=10)
