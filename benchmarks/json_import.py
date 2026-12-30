import json
import platform
import sqlite3
import subprocess
import sysconfig
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

RECORDS = 25_000


def main() -> None:
    executable = Path(sysconfig.get_path("scripts")) / "citestash"
    with TemporaryDirectory() as temporary:
        base = Path(temporary).resolve()
        root = base / "input"
        root.mkdir()
        source = root / "synthetic.json"
        vault = base / "vault"
        with source.open("w", encoding="utf-8", newline="\n") as output:
            output.write('{"records":[')
            for i in range(RECORDS):
                if i:
                    output.write(",")
                record = {
                    "id": i,
                    "title": f"Synthetic report {i}",
                    "category": f"group-{i % 20}",
                    "metrics": {"score": i % 100, "active": i % 2 == 0},
                }
                output.write(json.dumps(record, separators=(",", ":")))
            output.write("]}")

        print(
            platform.system(),
            platform.python_version(),
            "SQLite",
            sqlite3.sqlite_version,
        )
        print(f"records={RECORDS} source_bytes={source.stat().st_size}")
        for run in ("fresh", "unchanged"):
            start = perf_counter()
            result = subprocess.run(
                [str(executable), "import", str(root), "--vault", str(vault)],
                cwd=base,
                capture_output=True,
                text=True,
                check=True,
            )
            elapsed = perf_counter() - start
            size = sum(p.stat().st_size for p in vault.iterdir() if p.is_file())
            with closing(sqlite3.connect(vault / "vault.sqlite3")) as db:
                (count,) = db.execute("SELECT count(*) FROM passages").fetchone()
            print(run, result.stdout.strip())
            print(f"passages={count} seconds={elapsed:.3f} vault_bytes={size}")


if __name__ == "__main__":
    main()