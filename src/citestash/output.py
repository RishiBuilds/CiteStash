import os
import stat
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4


def _destination(db, vault, output, overwrite):
    path = output.expanduser().absolute()
    if (
        not path.name
        or ".." in path.parts
        or str(path).startswith(("\\\\", "//"))
        or (os.name == "nt" and any(os.path.isreserved(p) for p in path.parts[1:]))
    ):
        raise ValueError("Expected a local output file without traversal")
    parent = path.parent
    if any(p.is_symlink() or p.is_junction() for p in (parent, *parent.parents)):
        raise ValueError("Linked output directories are unsupported")
    parent = parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError("Output parent must be a directory")
    path = parent / path.name
    original = parent.stat()
    ancestors = {(str(original.st_dev), str(original.st_ino))}
    for folder in parent.parents:
        info = folder.stat()
        ancestors.add((str(info.st_dev), str(info.st_ino)))
    vault_info = vault.stat()
    if (
        parent.is_relative_to(vault)
        or (str(vault_info.st_dev), str(vault_info.st_ino)) in ancestors
        or path.name.casefold() == "vault.sqlite3"
        or path.name.casefold().startswith("vault.sqlite3-")
    ):
        raise ValueError("Cannot write into or over a vault")
    for root, device, inode in db.execute("""
        SELECT r.canonical_path,i.device,i.inode FROM roots r
        LEFT JOIN root_identities i ON i.root_id=r.id
    """):
        if parent.is_relative_to(Path(root)) or (device, inode) in ancestors:
            raise ValueError("Cannot write into an imported source folder")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path, original
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.is_junction():
        raise ValueError("Expected an unlinked regular output file")
    if not overwrite:
        raise FileExistsError("Output exists. Use --overwrite to replace it.")
    return path, original


@contextmanager
def stage_output(db, vault, output, overwrite, *, binary=False):
    target, original = _destination(db, vault, output, overwrite)
    parent = target.parent
    stage = parent / f".citestash-{uuid4().hex}.tmp"
    directory = None
    identity = None
    try:
        if os.name != "nt":
            directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            if not os.path.samestat(original, os.fstat(directory)):
                raise OSError("Output directory changed")
            stage = Path(stage.name)
        fd = os.open(
            stage,
            os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
            dir_fd=directory,
        )
        mode = "w+b" if binary else "w"
        options = {} if binary else {"encoding": "utf-8", "newline": "\n"}
        with os.fdopen(fd, mode, **options) as stream:
            identity = os.fstat(fd)
            if not os.path.samestat(original, parent.stat()):
                raise OSError("Output directory changed")
            yield stream, parent
            stream.flush()
            os.fsync(fd)
        checked, info = _destination(db, vault, output, overwrite)
        if checked != target or not os.path.samestat(original, info):
            raise OSError("Output directory changed")
        current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
        if current.st_nlink != 1 or not os.path.samestat(identity, current):
            raise OSError("Staged output changed")
        if overwrite:
            os.replace(
                stage,
                target if directory is None else target.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
            )
            identity = None
        elif directory is None:
            os.rename(stage, target)
            identity = None
        else:
            os.link(
                stage,
                target.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
    finally:
        try:
            if identity is not None:
                with suppress(FileNotFoundError):
                    current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
                    if os.path.samestat(identity, current):
                        os.unlink(stage, dir_fd=directory)
        finally:
            if directory is not None:
                os.close(directory)
