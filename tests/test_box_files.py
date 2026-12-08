"""Regression cases for no-clobber project and export publication."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from jv_curve_analyzer.core.box import BoxProject
from jv_curve_analyzer.services.box_files import document_digest, save_document


def _payload(kind: str, name: str = "Control") -> bytes:
    project = BoxProject()
    project.create_group(name, "#778899")
    if kind == "project":
        return project.to_json({}).encode("utf-8")
    return project.csv_bytes({"ff_percent": name == "Control"}, raw=kind == "raw")


@pytest.mark.parametrize("kind", ["project", "raw", "stats"])
def test_create_then_replace_confirmed_document_only(tmp_path: Path, kind: str) -> None:
    path = tmp_path / ("试验.JVBOX" if kind == "project" else "测量.CSV")
    old, new = _payload(kind), _payload(kind, "Batch 2")
    digest = save_document(path, old)
    assert digest == document_digest(path) == hashlib.sha256(old).hexdigest()
    with pytest.raises(FileExistsError):
        save_document(path, new)
    assert path.read_bytes() == old
    result = save_document(path, new, expected_digest=digest)
    assert result == document_digest(path) == hashlib.sha256(new).hexdigest()
    assert path.read_bytes() == new and list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("kind", ["project", "stats"])
def test_stale_confirmation_detects_same_length_and_time_change(tmp_path: Path, kind: str) -> None:
    path = tmp_path / ("experiment.jvbox" if kind == "project" else "export.csv")
    original = _payload(kind, "Batch 1")
    external = _payload(kind, "Batch 2")
    digest = save_document(path, original)
    before = path.stat()
    path.write_bytes(external)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert path.stat().st_size == before.st_size and external != original
    with pytest.raises(OSError, match="changed"):
        save_document(path, _payload(kind, "Batch 3"), expected_digest=digest)
    assert path.read_bytes() == external
    path.unlink()
    with pytest.raises(FileNotFoundError):
        save_document(path, original, expected_digest=digest)
    assert not path.exists()


@pytest.mark.parametrize(
    ("name", "existing", "replacement"),
    [
        ("source.csv", b"V (V),I (A)\r\n0,.001\r\n", _payload("raw")),
        ("table.csv", _payload("stats"), _payload("raw")),
        ("table.csv", _payload("raw"), _payload("stats")),
        ("broken.csv", b'"' * 150000 + b"x", _payload("stats")),
        ("project.jvbox", b"{}", _payload("project")),
        ("foreign.jvbox", b'{"format":"jv-curve-analyzer.box","version":2}', _payload("project")),
        ("project.jvbox", _payload("project"), _payload("raw")),
        ("project.csv", _payload("raw"), _payload("project")),
        ("notes.txt", b"notes", _payload("stats")),
    ],
    ids=[
        "instrument",
        "stats-to-raw",
        "raw-to-stats",
        "malformed-header",
        "foreign-json",
        "future-project",
        "csv-in-project",
        "project-in-csv",
        "other-suffix",
    ],
)
def test_never_replace_measurements_or_other_kinds(
    tmp_path: Path, name: str, existing: bytes, replacement: bytes
) -> None:
    path = tmp_path / name
    path.write_bytes(existing)
    with pytest.raises(ValueError):
        save_document(path, replacement, expected_digest=document_digest(path))
    assert path.read_bytes() == existing and list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("action", ["create", "delete", "write", "replace", "fail"])
def test_recheck_after_temp_write_and_always_clean_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    target = tmp_path / "sample.jvbox"
    original = _payload("project", "Batch 1")
    external = _payload("project", "Batch 2")
    digest = None if action == "create" else save_document(target, original)
    real_sync = os.fsync

    def interrupt(fd: int) -> None:
        real_sync(fd)
        if action == "fail":
            raise OSError("Disk full")
        if action == "create":
            target.write_bytes(external)
        elif action == "delete":
            target.unlink()
        elif action == "replace":
            other = tmp_path / "other.jvbox"
            other.write_bytes(original)
            other.replace(target)
        else:
            before = target.stat()
            target.write_bytes(external)
            os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))

    monkeypatch.setattr(os, "fsync", interrupt)
    with pytest.raises(OSError):
        save_document(target, _payload("project", "Local"), expected_digest=digest)
    if action == "delete":
        assert list(tmp_path.iterdir()) == []
    else:
        assert list(tmp_path.iterdir()) == [target]
        assert target.read_bytes() == (original if action in ("fail", "replace") else external)


def test_reject_directory_and_symlink_before_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError):
        document_digest(tmp_path)
    link = tmp_path / "link.csv"
    monkeypatch.setattr(Path, "lstat", lambda *_: os.stat_result((0o120777,) + (0,) * 9))
    monkeypatch.setattr(Path, "open", lambda *_a, **_k: pytest.fail("Followed a link"))
    with pytest.raises(ValueError):
        document_digest(link)


@pytest.mark.skipif(os.name != "nt", reason="Windows device and stream names")
def test_windows_rejects_alternate_streams(tmp_path: Path) -> None:
    target = tmp_path / "source.csv:report.csv"
    with pytest.raises(ValueError):
        save_document(target, _payload("stats"))
    assert list(tmp_path.iterdir()) == []
