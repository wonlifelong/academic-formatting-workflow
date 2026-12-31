"""Exclusive local CLI outputs. MCP publication has additional workspace checks."""
import os
from contextlib import contextmanager
from pathlib import Path
from shutil import copyfileobj


@contextmanager
def private_output(path: Path, *, binary=False):
    # O_EXCL also rejects dangling symlinks. On Windows the parent's ACL applies.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb" if binary else "w", encoding=None if binary else "utf-8",
                   newline=None if binary else "\n") as stream:
        created = os.fstat(fd)
        try:
            yield stream
            stream.flush()
            os.fsync(fd)
        except BaseException:
            try:
                stream.close()
            except OSError:
                pass
            try:
                if os.path.samestat(created, path.lstat()):
                    path.unlink()
            except OSError:
                pass
            raise


def publish_copy(candidate: Path, output: Path):
    with candidate.open("rb") as reader, private_output(output, binary=True) as writer:
        copyfileobj(reader, writer)
