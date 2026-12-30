import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen


def verify(path, digest):
    with path.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {path.name}")


def download(item):
    path, digest, url = item
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as temp:
            pending = Path(temp) / path.name
            with urlopen(url, timeout=180) as src, pending.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            verify(pending, digest)
            pending.rename(path)
    verify(path, digest)


def install(files, home):
    for path, digest, _ in files:
        verify(path, digest)
    home.mkdir(parents=True, exist_ok=False, mode=0o700)
    with TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        member = "Library/bin/micromamba.exe" if os.name == "nt" else "bin/micromamba"
        program = work / Path(member).name
        with tarfile.open(files[0][0]) as archive:
            program.write_bytes(archive.extractfile(member).read())
        program.chmod(0o700)
        listing = work / "explicit.txt"
        listing.write_text(
            "@EXPLICIT\n"
            + "".join(f"{path.as_uri()}#{digest}\n" for path, digest, _ in files[2:]),
            encoding="utf-8",
        )
        subprocess.run(
            [
                str(program),
                "create",
                "--no-rc",
                "--offline",
                "--yes",
                "--quiet",
                "--copy",
                "--root-prefix",
                str(work / "cache"),
                "--prefix",
                str(home / "runtime"),
                "--file",
                str(listing),
            ],
            cwd=work,
            check=True,
        )
    data = home / "tessdata"
    data.mkdir()
    shutil.copyfile(files[1][0], data / "eng.traineddata")
    exe = (
        home
        / "runtime"
        / ("Library/bin/tesseract.exe" if os.name == "nt" else "bin/tesseract")
    )
    for args, expected in [
        (["--version"], "5.5.6"),
        (["--tessdata-dir", str(data), "--list-langs"], "eng"),
    ]:
        result = subprocess.run(
            [str(exe), *args], capture_output=True, text=True, timeout=10, check=True
        )
        print(result.stdout.strip())
        if expected not in result.stdout:
            raise ValueError("Unexpected OCR installation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "install"])
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--platform", choices=["linux-64", "win-64"])
    parser.add_argument("--home", type=Path)
    args = parser.parse_args()
    native = {"win32": "win-64", "linux": "linux-64"}.get(sys.platform)
    target = args.platform or native
    if not target:
        parser.error("Choose an available target platform")
    lock = Path(__file__).with_name(target + ".lock")
    files = []
    for line in lock.read_text(encoding="ascii").splitlines():
        digest, url = line.split()
        files.append(
            (
                args.bundle.resolve()
                / target
                / url.split("/")[-2]
                / url.split("/")[-1],
                digest,
                url,
            )
        )
    if args.action == "prepare":
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(download, files))
        print(f"Verified {len(files)} artifacts for {target}")
    else:
        if target != native or platform.machine().lower() not in ("x86_64", "amd64"):
            parser.error("Install on the matching x86-64 target")
        if not args.home or not args.home.is_absolute():
            parser.error("Supply an absolute --home for a new directory")
        install(files, args.home)


if __name__ == "__main__":
    main()
