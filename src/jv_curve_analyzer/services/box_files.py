"""Publish a complete box project or table only over the confirmed version."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import stat
import tempfile
from pathlib import Path
from typing import BinaryIO

from jv_curve_analyzer.core.box import RAW_HEADERS, STATS_HEADERS

_CHANGED = "The destination changed. Save again under a new name."


def _kind(suffix: str, stream: BinaryIO) -> str:
    """Check the document signature without loading any referenced measurements."""
    if suffix == ".csv":
        # Both export headers fit in a single line. Bound reads of unrelated files.
        try:
            header = tuple(
                next(csv.reader([stream.readline(4096).decode("utf-8-sig")], strict=True))
            )
        except csv.Error as error:
            raise ValueError("This file is not a box plot table.") from error
        if header == RAW_HEADERS:
            return "measurements"
        if header == STATS_HEADERS:
            return "statistics"
    elif suffix == ".jvbox":
        try:
            document = json.load(stream)
        except RecursionError as error:
            raise ValueError("Malformed box plot project.") from error
        if (
            isinstance(document, dict)
            and document.get("format") == "jv-curve-analyzer.box"
            and type(document.get("version")) is int
            and document["version"] == 1
            and isinstance(document.get("groups"), list)
            and isinstance(document.get("items"), list)
            and isinstance(document.get("settings"), dict)
        ):
            return "project"
    raise ValueError("Choose a new name. Expected a box plot project or table.")


def _check_path(path: Path) -> None:
    if os.name == "nt" and os.path.isreserved(path):
        raise ValueError("Choose a regular document path.")


def _same_file(before: os.stat_result, after: os.stat_result) -> bool:
    return (
        os.path.samestat(before, after)
        and before.st_size == after.st_size
        and before.st_mtime_ns == after.st_mtime_ns
    )


def _snapshot(path: Path, kind: str | None = None) -> tuple[os.stat_result, str]:
    _check_path(path)
    before = path.lstat()
    if (
        not stat.S_ISREG(before.st_mode)
        or getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("Choose a regular file instead of a link or directory.")
    with path.open("rb") as stream:
        if not _same_file(before, os.fstat(stream.fileno())):
            raise OSError(_CHANGED)
        if kind is not None:
            if _kind(path.suffix.lower(), stream) != kind:
                raise ValueError("Choose a new name. This is a different type of box plot export.")
            stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if not _same_file(before, path.lstat()):
        raise OSError(_CHANGED)
    return before, digest


def document_digest(path: Path) -> str:
    """Fingerprint the exact bytes before asking for permission to replace them."""
    return _snapshot(path)[1]


def save_document(target: Path, data: bytes, *, expected_digest: str | None = None) -> str:
    """Create exclusively, or replace only the same kind and confirmed SHA-256."""
    _check_path(target)
    kind = _kind(target.suffix.lower(), io.BytesIO(data))
    new_digest = hashlib.sha256(data).hexdigest()
    existing = None
    if expected_digest is not None:
        existing, digest = _snapshot(target, kind)
        if digest != expected_digest:
            raise OSError(_CHANGED)

    stream = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if existing is None:
            if os.name == "nt":
                # Windows rename rejects an existing target, including on FAT/exFAT.
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
        else:
            # Re-check content too. Removable drives can have coarse timestamps.
            now, digest = _snapshot(target)
            if not _same_file(existing, now) or digest != expected_digest:
                raise OSError(_CHANGED)
            os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return new_digest
