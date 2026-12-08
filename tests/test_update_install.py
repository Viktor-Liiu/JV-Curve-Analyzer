"""Regression tests for the portable updater. No network or GUI processes required."""

from __future__ import annotations

import hashlib
import stat
import sys
import zipfile
from pathlib import Path

import pytest

from jv_curve_analyzer.services import update_install as installer
from jv_curve_analyzer.services.update_feed import UpdateError


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "portable app"
    directory.mkdir()
    (directory / installer._EXE).write_bytes(b"old")
    (directory / "_internal").mkdir()
    (directory / "_internal" / "old.dll").write_bytes(b"old runtime")
    (directory / "README.txt").write_text("original")
    (directory / "Device 4.csv").write_text("unaltered")
    installer.write_runtime_manifest(directory)
    monkeypatch.setattr(installer, "__version__", "1.0.0")
    monkeypatch.setattr(installer, "_check_binary", lambda path, version: None)
    return directory


def _archive(root: Path, extra: str | zipfile.ZipInfo | None = None) -> tuple[Path, str]:
    path = root.parent / "test.zip"
    with zipfile.ZipFile(path, "w") as z:
        files = {
            name: hashlib.sha256(b"new").digest()
            for name in installer._REQUIRED
            if name != installer._MANIFEST
        }
        for item in sorted(files):
            z.writestr(item, b"new")
        z.writestr(installer._MANIFEST, installer._manifest_digest(files))
        if extra is not None:
            z.writestr(extra, b"extra")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def _stage(root: Path) -> Path:
    path, digest = _archive(root)
    return installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)


def test_prepare_and_discard_leave_existing_files_untouched(root: Path) -> None:
    staged = _stage(root)
    assert staged.parent == root
    assert (staged / "app" / installer._EXE).read_bytes() == b"new"
    installer.discard_update(staged)
    installer.discard_update(root)
    assert not staged.exists()
    assert (root / installer._EXE).read_bytes() == b"old"
    assert (root / "Device 4.csv").read_text() == "unaltered"


@pytest.mark.parametrize(
    "entry",
    [
        "../foreign",
        "_internal/../old.dll",
        "D:/bad",
        "_internal/C:evil",
        r"_internal\..\bad",
        "_internal//empty",
        "_internal/bad./folder",
        "_internal/AUX.txt",
        "_internal/Q/abc:stream",
        "_internal/Base_Library.zip",
        "unexpected.exe",
        "_internal/HELPER~1.DLL",
    ],
)
def test_rejects_unsafe_windows_paths(root: Path, entry: str) -> None:
    path, digest = _archive(root, entry)
    with pytest.raises(UpdateError, match="unsafe"):
        installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)
    assert not list(root.glob(".jv-update-*"))


def test_rejects_links_bombs_and_wrong_binary(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    link = zipfile.ZipInfo("_internal/link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    path, digest = _archive(root, link)
    with pytest.raises(UpdateError, match="unsafe"):
        installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)
    path, digest = _archive(root)
    with monkeypatch.context() as patch:
        patch.setattr(installer, "_MAX_EXPANDED", 1)
        with pytest.raises(UpdateError, match="size"):
            installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)

    def reject(path: Path, version: str) -> None:
        raise UpdateError("wrong version")

    monkeypatch.setattr(installer, "_check_binary", reject)
    with pytest.raises(UpdateError, match="wrong version"):
        installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)
    assert not list(root.glob(".jv-update-*"))


def test_rejects_changed_archive_and_replayed_version(root: Path) -> None:
    path, digest = _archive(root)
    for version in ("1.0.0", "0.9.9", "1.1b", "1.2.3/../"):
        with pytest.raises(UpdateError, match="newer"):
            installer.prepare_update(path, root, version, expected_sha256=digest)
    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(UpdateError, match="SHA-256"):
        installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)


@pytest.mark.skipif(sys.platform != "win32", reason="The released program runs on Windows.")
def test_reject_changed_payload_before_launch(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staged = _stage(root)
    (staged / "app" / "_internal" / "injected.dll").write_bytes(b"malicious")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(root / installer._EXE))
    with pytest.raises(UpdateError, match="changed"):
        installer.launch_update(staged, root)
    installer.discard_update(staged)


def test_switch_preserves_user_files_and_backup(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _stage(root)
    monkeypatch.setattr(installer, "_spawn", lambda directory, session, token: object())
    monkeypatch.setattr(installer, "_await_marker", lambda child, marker, timeout: None)
    installer._replace_and_restart(staged, installer._pending[staged])
    (backup,) = root.glob(".jv-backup-*")
    assert (backup / installer._EXE).read_bytes() == b"old"
    assert (backup / "_internal" / "old.dll").read_bytes() == b"old runtime"
    assert (root / installer._EXE).read_bytes() == b"new"
    assert (root / "Device 4.csv").read_text() == "unaltered"
    installer.discard_update(staged)


def test_failure_before_gui_ready_restores_old_runtime(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _stage(root)

    def fail(*args: object, **kwargs: object) -> None:
        raise UpdateError("failed startup")

    monkeypatch.setattr(installer, "_spawn", lambda directory, session, token: object())
    monkeypatch.setattr(installer, "_await_marker", fail)
    with pytest.raises(UpdateError, match="failed startup"):
        installer._replace_and_restart(staged, installer._pending[staged])
    assert (root / installer._EXE).read_bytes() == b"old"
    assert (root / "_internal" / "old.dll").read_bytes() == b"old runtime"
    assert (root / "README.txt").read_text() == "original"
    assert (root / "Device 4.csv").read_text() == "unaltered"
    installer.discard_update(staged)


def test_no_command_line_target_for_update_helper(root: Path) -> None:
    assert installer.run_update_helper(["123", str(root)]) == 2
    assert (root / installer._EXE).read_bytes() == b"old"


@pytest.mark.skipif(sys.platform != "win32", reason="Waits on a Windows process handle.")
def test_helper_authenticates_and_waits_for_a_real_process(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    # The subprocess waits for the actual on-disk handshake. A fixed delay would race on CI.
    staged = root / "handshake"
    staged.mkdir()
    code = """
from pathlib import Path
import sys, time
marker = Path(sys.argv[1])
for _ in range(500):
    if marker.is_file():
        sys.exit(0)
    time.sleep(0.02)
sys.exit(1)
"""
    monkeypatch.setattr(installer, "_EXE", sys._base_executable)
    with subprocess.Popen(
        [sys._base_executable, "-I", "-B", "-c", code, str(staged / "waiting")],
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as process:
        installer._wait_for_parent(staged, process.pid)
        assert process.poll() == 0


def test_partial_runtime_move_restores_original_files(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _stage(root)
    original_rename = Path.rename

    def fail_move(path: Path, target: Path) -> Path:
        if path == staged / "app" / "_internal":
            raise PermissionError("runtime is busy")
        return original_rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_move)
    with pytest.raises(PermissionError, match="runtime is busy"):
        installer._replace_and_restart(staged, installer._pending[staged])
    assert (root / installer._EXE).read_bytes() == b"old"
    assert (root / "_internal" / "old.dll").read_bytes() == b"old runtime"
    assert (root / "Device 4.csv").read_text() == "unaltered"
    installer.discard_update(staged)


def test_free_space_and_extraction_cancellation_leave_runtime_untouched(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    path, digest = _archive(root)
    with monkeypatch.context() as patch:
        patch.setattr(installer.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
        with pytest.raises(UpdateError, match="Insufficient"):
            installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)
    calls = iter((False, False, True))
    with pytest.raises(installer.UpdateCancelled):
        installer.prepare_update(
            path, root, "1.1.0", expected_sha256=digest, cancel_requested=lambda: next(calls)
        )
    assert not list(root.glob(".jv-update-*"))
    assert (root / installer._EXE).read_bytes() == b"old"


@pytest.mark.parametrize("entry", ["README.txt", "_internal/private.csv", "_internal/old.dll"])
def test_modified_application_files_are_never_replaced(root: Path, entry: str) -> None:
    staged = _stage(root)
    (root / entry).write_bytes(b"personal")
    with pytest.raises(UpdateError, match="packaged files"):
        installer._replace_and_restart(staged, installer._pending[staged])
    assert (root / entry).read_bytes() == b"personal"
    assert (root / installer._EXE).read_bytes() == b"old"
    assert not list(root.glob(".jv-backup-*"))
    installer.discard_update(staged)


@pytest.mark.parametrize("entry", ["Qt6Core.dll", "unexpected.PYD", "qt.conf", "app.exe.local"])
def test_no_restart_beside_foreign_libraries(root: Path, entry: str) -> None:
    staged = _stage(root)
    (root / entry).write_bytes(b"unexpected")
    with pytest.raises(UpdateError, match="libraries"):
        installer._replace_and_restart(staged, installer._pending[staged])
    assert (root / entry).read_bytes() == b"unexpected"
    installer.discard_update(staged)


def test_reject_invalid_manifest(root: Path) -> None:
    path, digest = _archive(root, "_internal/foreign.dll")
    with pytest.raises(UpdateError, match="manifest"):
        installer.prepare_update(path, root, "1.1.0", expected_sha256=digest)
    assert not list(root.glob(".jv-update-*"))


def test_prune_only_intact_earlier_backup(root: Path) -> None:
    import shutil

    backups = [root / (".jv-backup-" + char * 32) for char in "abcde"]
    for path in backups:
        path.mkdir()
        for name in installer._MANAGED:
            if (root / name).is_dir():
                shutil.copytree(root / name, path / name)
            else:
                shutil.copy2(root / name, path / name)
    keep, old, changed, extra, internal = backups
    (changed / "README.txt").write_text("personal")
    (extra / "result.csv").write_text("personal")
    (internal / "_internal" / "result.csv").write_text("personal")
    installer._prune_backups(root, keep)
    assert keep.is_dir() and not old.exists()
    assert (changed / "README.txt").read_text() == "personal"
    assert (extra / "result.csv").read_text() == "personal"
    assert (internal / "_internal" / "result.csv").read_text() == "personal"


def test_tampering_between_rename_and_restart_rolls_back(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = _stage(root)
    original = Path.rename

    def move(path: Path, target: Path) -> Path:
        moved = original(path, target)
        if path == staged / "app" / "README.txt":
            (root / "_internal" / "unexpected.dll").write_bytes(b"new file")
        return moved

    monkeypatch.setattr(Path, "rename", move)
    monkeypatch.setattr(installer, "_spawn", lambda *_: pytest.fail("unverified restart"))
    with pytest.raises(UpdateError, match="changed before restart"):
        installer._replace_and_restart(staged, installer._pending[staged])
    assert (root / installer._EXE).read_bytes() == b"old"
    assert (root / "_internal" / "old.dll").read_bytes() == b"old runtime"
    installer.discard_update(staged)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows kernel events")
def test_multiple_running_instances_block_replacement(root: Path) -> None:
    import _winapi

    first = installer._instance_handle(root, exclusive=False)
    second = installer._instance_handle(root, exclusive=False)
    _winapi.CloseHandle(first)
    try:
        with pytest.raises(UpdateError, match="other instances"):
            installer._instance_handle(root, exclusive=True)
    finally:
        _winapi.CloseHandle(second)
    exclusive = installer._instance_handle(root, exclusive=True)
    try:
        with pytest.raises(UpdateError, match="other instances"):
            installer._instance_handle(root, exclusive=False)
        successor = installer._instance_handle(root, exclusive=False, replacement=True)
        _winapi.CloseHandle(successor)
    finally:
        installer._release_exclusive(exclusive)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing semantics")
def test_locked_readme_causes_transaction_rollback(root: Path) -> None:
    staged = _stage(root)
    with (root / "README.txt").open("rb") as locked:
        with pytest.raises(PermissionError):
            installer._replace_and_restart(staged, installer._pending[staged])
        assert locked.read() == b"original"
    assert (root / installer._EXE).read_bytes() == b"old"
    assert (root / "_internal" / "old.dll").read_bytes() == b"old runtime"
    assert not list(root.glob(".jv-backup-*"))
    installer.discard_update(staged)


def test_helper_cannot_impersonate_unrelated_process(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    helper = root / (".jv-update-" + "a" * 32) / "helper" / installer._EXE
    monkeypatch.setattr(sys, "executable", str(helper))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert installer.run_update_helper([str(os.getpid()), "a" * 64]) == 2


@pytest.mark.parametrize("foreign", ["personal.csv", "app/personal.csv", "helper/private.csv"])
def test_scratch_cleanup_preserves_unknown_files(
    root: Path, monkeypatch: pytest.MonkeyPatch, foreign: str
) -> None:
    import shutil

    staged = _stage(root)
    shutil.copytree(staged / "app", staged / "helper")
    (staged / "complete").touch()
    target = staged / foreign
    target.write_text("do not remove")
    monkeypatch.setattr(installer.time, "sleep", lambda _: None)
    installer._cleanup_helper(staged)
    assert target.read_text() == "do not remove"
    target.unlink()
    installer._cleanup_helper(staged)
    assert not staged.exists()
    installer._pending.pop(staged)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows network paths")
def test_unc_install_rejected_before_access(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(installer, "_guard", lambda _: pytest.fail("unexpected network access"))
    with pytest.raises(UpdateError, match="local drive"):
        installer._check_launch_directory(Path(r"\\server.invalid\share\app"))


def test_startup_proof_is_bound_to_launch(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    staged = _stage(root)
    (staged / "waiting").touch()
    (staged / "started").touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(root / installer._EXE))
    monkeypatch.setenv(installer._READY_ENV, staged.name)
    monkeypatch.setenv(installer._TOKEN_ENV, "../not-a-token")
    installer.signal_update_ready()
    assert not list(staged.glob("started-*"))
    monkeypatch.setenv(installer._READY_ENV, staged.name)
    monkeypatch.setenv(installer._TOKEN_ENV, "a" * 32)
    monkeypatch.setattr(installer.Thread, "start", lambda self: None)
    installer.signal_update_ready()
    assert (staged / ("started-" + "a" * 32)).is_file()
    installer.discard_update(staged)
