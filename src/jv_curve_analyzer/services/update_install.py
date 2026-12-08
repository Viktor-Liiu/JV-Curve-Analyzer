"""Transactional updates for the portable Windows build. Call preparation/launch off the UI thread.

Only the documented package entries are moved. Keep the old runtime in a separate backup,
and require the new main window to acknowledge startup before retiring the update helper.
"""

from __future__ import annotations

import ctypes
import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import zipfile
import zlib
from pathlib import Path, PureWindowsPath
from threading import Thread
from uuid import uuid4

from jv_curve_analyzer.services.update_feed import CancelRequested, UpdateCancelled, UpdateError
from jv_curve_analyzer.version import __version__

_EXE = "JV Curve Analyzer.exe"
_MANAGED = (_EXE, "_internal", "README.txt")
_MANIFEST = "_internal/jv-runtime.sha256"
_BACKUP = re.compile(r"\.jv-backup-[a-f0-9]{32}")
_REQUIRED = {
    _MANIFEST,
    _EXE,
    "README.txt",
    "_internal/base_library.zip",
    "_internal/PySide6/QtCore.pyd",
    "_internal/PySide6/plugins/platforms/qwindows.dll",
}
_STAGE = re.compile(r"\.jv-update-[a-f0-9]{32}")
_READY_ENV = "JV_ANALYZER_UPDATE_SESSION"
_TOKEN_ENV = "JV_ANALYZER_STARTUP_TOKEN"
_MAX_ARCHIVE = 512 * 1024**2
_MAX_EXPANDED = 1024**3
_MAX_FILES = 12_000
# A caller cannot ask us to launch or discard an arbitrary path by forging a directory name.
_pending: dict[Path, str] = {}


def _guard(path: Path) -> None:
    """Reject all Windows reparse points, including junctions, before resolving any link."""
    if not path.is_absolute() or ".." in path.parts:
        raise UpdateError("A local absolute installation path is required.")
    for part in (*reversed(path.parents), path):
        _guard_entry(part)


def _guard_entry(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise UpdateError("Updating through a junction or symbolic link is unsafe.")


def _check_binary(exe: Path, version: str | None) -> str:
    """Read Windows version resources as data without loading executable code."""
    api = ctypes.WinDLL("version.dll", use_last_error=True)
    size = api.GetFileVersionInfoSizeW(str(exe), None)
    if not 0 < size <= 1024 * 1024:
        raise UpdateError("Cannot verify the Windows version information.")
    data = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(exe), 0, size, data):
        raise UpdateError("Cannot read the Windows version information.")
    for name, expected in (
        ("ProductName", "J-V Curve Analyzer"),
        ("OriginalFilename", _EXE),
        ("ProductVersion", version),
        ("FileVersion", version),
    ):
        value = ctypes.c_void_p()
        length = ctypes.c_uint()
        key = "\\StringFileInfo\\040904B0\\" + name
        if not api.VerQueryValueW(data, key, ctypes.byref(value), ctypes.byref(length)):
            raise UpdateError("Missing product identity in Windows version information.")
        if not value.value or not 1 <= length.value <= 100:
            raise UpdateError("Unexpected update product or version.")
        actual = ctypes.wstring_at(value.value, length.value - 1)
        if name == "ProductVersion" and version is None:
            if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}", actual):
                raise UpdateError("Invalid installed product version.")
            version = actual
        if actual != (version if expected is None else expected):
            raise UpdateError("Unexpected update product or version.")
    if version is None:
        raise UpdateError("Missing product version.")
    return version


def _entries(bundle: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Validate names using Windows semantics, independent of the test host."""
    items: dict[str, zipfile.ZipInfo] = {}
    seen: set[str] = set()
    total = 0
    if len(bundle.filelist) > _MAX_FILES:
        raise UpdateError("Too many files in the update.")
    for entry in bundle.infolist():
        raw = entry.orig_filename.replace("\\", "/")
        name = raw.removesuffix("/")
        parts = name.split("/")
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if (
            len(name) > 500
            or len(parts) > 32
            or any(
                not part
                or part.endswith((" ", "."))
                or "~" in part
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or os.path.isreserved(part)
                for part in parts
            )
            or PureWindowsPath(name).anchor
            or (name not in (_EXE, "README.txt") and parts[0] != "_internal")
            or name.casefold() in seen
            or kind not in (0, stat.S_IFREG, stat.S_IFDIR)
            or entry.external_attr & 0x400
            or entry.flag_bits & 1
            or entry.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
        ):
            raise UpdateError("The update contains an unsafe or duplicate entry.")
        seen.add(name.casefold())
        if raw.endswith("/"):
            if entry.file_size or parts[0] != "_internal":
                raise UpdateError("Invalid directory in update.")
            continue
        total += entry.file_size
        if total > _MAX_EXPANDED or entry.file_size > max(1, entry.compress_size) * 250:
            raise UpdateError("The expanded update exceeds its size limit.")
        items[name] = entry
    if not _REQUIRED.issubset(items):
        raise UpdateError("The release does not contain the complete portable application.")
    return items


def _manifest_digest(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for key, value in sorted(files.items()):
        digest.update(key.encode("utf-8") + b"\0" + value)
    return digest.hexdigest()


def _fingerprint(root: Path, *, managed: bool = False, omit_manifest: bool = False) -> str:
    """Hash all launchable content against trusted ZIP bytes. Refuse all reparse points."""
    _guard(root)
    hashes: dict[str, bytes] = {}
    for base, dirs, files in root.walk(on_error=_raise_io):
        _guard(base)
        if managed and base == root:
            dirs[:] = [name for name in dirs if name == "_internal"]
            files = [name for name in files if name in (_EXE, "README.txt")]
        for folder in dirs:
            _guard_entry(base / folder)
        for name in files:
            path = base / name
            _guard_entry(path)
            if omit_manifest and path == root / _MANIFEST:
                continue
            if not path.is_file() or path.stat().st_nlink != 1:
                raise UpdateError("Unexpected file in the update.")
            with path.open("rb") as source:
                hashes[path.relative_to(root).as_posix()] = hashlib.file_digest(
                    source, "sha256"
                ).digest()
    return _manifest_digest(hashes)


def write_runtime_manifest(root: Path) -> None:
    """Stamp a fresh Windows build so updates can distinguish local edits from package files."""
    digest = _fingerprint(root, managed=True, omit_manifest=True)
    with (root / _MANIFEST).open("x", encoding="ascii") as handle:
        handle.write(digest)


def _verify_installation(root: Path) -> None:
    """Never move a user's replacement README or additions in the managed runtime."""
    manifest = root / _MANIFEST
    _guard(manifest)
    if manifest.stat().st_size != 64 or _fingerprint(
        root, managed=True, omit_manifest=True
    ) != manifest.read_text("ascii"):
        raise UpdateError(
            "The packaged files have changed. Save local edits elsewhere and restore the "
            "original README.txt, executable and _internal folder before updating."
        )


def _check_launch_directory(root: Path) -> None:
    """Do not run a replacement next to unexpected DLL search or redirection files."""
    if root.drive.startswith("\\") or (
        sys.platform == "win32" and ctypes.WinDLL("kernel32").GetDriveTypeW(root.anchor) == 4
    ):
        raise UpdateError("Move the portable application to a local drive before updating.")
    _guard(root)
    for item in root.iterdir():
        if item.suffix.lower() in {".dll", ".pyd", ".local", ".manifest"} or (
            item.name.casefold() == "qt.conf"
        ):
            raise UpdateError("Move unrecognized libraries out of the app folder before updating.")


def _prune_backups(root: Path, keep: Path) -> None:
    """Retain the last good version. Leave changed, unrecognized and legacy folders alone."""
    for path in root.iterdir():
        if path == keep or not _BACKUP.fullmatch(path.name):
            continue
        try:
            _guard(path)
            if {item.name for item in path.iterdir()} != set(_MANAGED):
                continue
            _verify_installation(path)
            shutil.rmtree(path)
        except OSError, UpdateError, UnicodeError:
            continue


def _raise_io(error: OSError) -> None:
    raise error


def _remove_scratch(staged: Path) -> None:
    if not _STAGE.fullmatch(staged.name):
        raise UpdateError("Invalid update directory.")
    _guard(staged)
    shutil.rmtree(staged)


def discard_update(staged: Path) -> None:
    """Only unclaimed sessions created by this process can be cancelled."""
    if _pending.pop(staged, None) is not None:
        try:
            _remove_scratch(staged)
        except OSError as exc:
            raise UpdateError("Cannot remove the temporary update folder.") from exc


def prepare_update(
    archive: Path,
    install_dir: Path,
    version: str,
    *,
    expected_sha256: str,
    cancel_requested: CancelRequested | None = None,
) -> Path:
    """Verify a single immutable download snapshot, then extract to the installation volume."""
    if not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}", version) or tuple(
        map(int, version.split("."))
    ) <= tuple(map(int, __version__.split("."))):
        raise UpdateError("The new release must be newer than the installed version.")
    staged: Path | None = None
    try:
        _check_launch_directory(install_dir)
        for name in (_EXE, "_internal"):
            _guard(install_dir / name)
        with archive.open("rb") as source:
            raw = source.read(_MAX_ARCHIVE + 1)
        if len(raw) > _MAX_ARCHIVE or hashlib.sha256(raw).hexdigest() != expected_sha256.lower():
            raise UpdateError("The update archive failed its SHA-256 check.")
        with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            entries = _entries(bundle)
            required = 2 * sum(entry.file_size for entry in entries.values()) + 32 * 1024**2
            if shutil.disk_usage(install_dir).free < required:
                raise UpdateError("Insufficient free space to stage this update.")
            target = install_dir / (".jv-update-" + uuid4().hex)
            target.mkdir(mode=0o700)
            staged = target
            payload = staged / "app"
            payload.mkdir()
            hashes: dict[str, bytes] = {}
            for name, entry in entries.items():
                if cancel_requested is not None and cancel_requested():
                    raise UpdateCancelled("Update cancelled.")
                dest = payload / name
                folder = payload
                for part in name.split("/")[:-1]:
                    folder = folder / part
                    if not folder.exists():
                        folder.mkdir()
                    _guard_entry(folder)
                # Bind the digest to the verified archive bytes, not to a re-read of the disk.
                digest = hashlib.sha256()
                with bundle.open(entry) as src, dest.open("xb") as out:
                    while block := src.read(1024**2):
                        if cancel_requested is not None and cancel_requested():
                            raise UpdateCancelled("Update cancelled.")
                        digest.update(block)
                        out.write(block)
                    hashes[name] = digest.digest()
                    if out.tell() != entry.file_size:
                        raise UpdateError("Truncated update file.")
        _check_binary(payload / _EXE, version)
        content = {name: value for name, value in hashes.items() if name != _MANIFEST}
        if hashes[_MANIFEST] != hashlib.sha256(_manifest_digest(content).encode("ascii")).digest():
            raise UpdateError("The package runtime manifest is invalid.")
        _pending[staged] = _manifest_digest(hashes)
        return staged
    except (OSError, ValueError, EOFError, zipfile.BadZipFile, RuntimeError, zlib.error) as exc:
        if staged is not None:
            _remove_scratch(staged)
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError(
            "Cannot unpack the update. Check the ZIP and folder permissions."
        ) from exc


def _spawn(
    directory: Path, *arguments: str, session: str | None = None, token: str | None = None
) -> subprocess.Popen[bytes]:
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    env.pop(_READY_ENV, None)
    env.pop(_TOKEN_ENV, None)
    for key in ("PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.pop(key, None)
    windows = Path(os.environ["SystemRoot"])
    env["PATH"] = os.pathsep.join((str(windows / "System32"), str(windows)))
    if session:
        env[_READY_ENV] = session
    if token:
        env[_TOKEN_ENV] = token
    return subprocess.Popen(
        [str(directory / _EXE), *arguments],
        cwd=directory,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
        close_fds=True,
    )


def _await_marker(child: subprocess.Popen[bytes], marker: Path, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while child.poll() is None:
        if marker.is_file():
            return
        if time.monotonic() >= deadline:
            child.terminate()
            child.wait(timeout=10)
            raise UpdateError("The update process did not start in time.")
        time.sleep(0.1)
    raise UpdateError("The update process exited before startup completed.")


def launch_update(staged: Path, install_dir: Path) -> None:
    """Handshake with a detached copy of the verified runtime before asking the GUI to exit."""
    if (
        sys.platform != "win32"
        or not getattr(sys, "frozen", False)
        or Path(sys.executable) != install_dir / _EXE
        or staged.parent != install_dir
        or staged not in _pending
    ):
        raise UpdateError("Updates require the installed portable Windows application.")
    try:
        digest = _pending[staged]
        app = staged / "app"
        if _fingerprint(app) != digest:
            raise UpdateError("The staged update changed. Download it again.")
        _check_launch_directory(install_dir)
        _verify_installation(install_dir)
        # Windows cannot replace a running EXE or its DLLs. The helper runs in a separate
        # verified copy and never loads code out of the folder that will be replaced.
        helper = staged / "helper"
        shutil.copytree(app, helper, symlinks=True)
        if _fingerprint(helper) != digest:
            raise UpdateError("The temporary helper failed verification.")
        if any((staged / name).exists() for name in ("started", "waiting", "complete")):
            raise UpdateError("Unexpected update session markers.")
        child = _spawn(helper, "--apply-update", str(os.getpid()), digest)
        _await_marker(child, staged / "waiting", timeout=30)
        del _pending[staged]
    except (OSError, subprocess.SubprocessError) as exc:
        raise UpdateError("Cannot start the update helper. No files were replaced.") from exc


def _replace_and_restart(staged: Path, expected: str) -> None:
    """Move only managed paths. Never replace the directory containing the user's files."""
    root = staged.parent
    payload = staged / "app"
    if _fingerprint(payload) != expected:
        raise UpdateError("The staged update changed before installation.")
    _check_launch_directory(root)
    _verify_installation(root)
    backup = root / (".jv-backup-" + staged.name.removeprefix(".jv-update-"))
    backup.mkdir(mode=0o700)
    saved: list[str] = []
    installed: list[str] = []
    try:
        for name in _MANAGED:
            old = root / name
            if old.exists():
                _guard(old)
                old.rename(backup / name)
                saved.append(name)
        for name in _MANAGED:
            (payload / name).rename(root / name)
            installed.append(name)
        _check_launch_directory(root)
        if _fingerprint(root, managed=True) != expected or (staged / "started").exists():
            raise UpdateError("The installed update changed before restart.")
        # Bind acknowledgement to this launch. A pre-planted fixed marker cannot commit it.
        token = uuid4().hex
        child = _spawn(root, session=staged.name, token=token)
        _await_marker(child, staged / f"started-{token}", timeout=60)
    except Exception:
        # Windows rename refuses to clobber an unrelated file created during the update.
        recovery_errors: list[OSError] = []
        for source, target, names in ((root, payload, installed), (backup, root, saved)):
            for name in reversed(names):
                try:
                    (source / name).rename(target / name)
                except OSError as exc:
                    recovery_errors.append(exc)
        if recovery_errors:
            raise UpdateError(f"Some files are in use. Restore the backup at {backup}.") from (
                recovery_errors[0]
            )
        backup.rmdir()
        raise
    try:
        _prune_backups(root, backup)
    except OSError:
        pass


def _wait_for_parent(staged: Path, pid: int) -> None:
    import _winapi

    handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | 0x1000, False, pid)
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_ulong(len(buffer))
        query = ctypes.WinDLL("kernel32").QueryFullProcessImageNameW
        if (
            not query(ctypes.c_void_p(handle), 0, buffer, ctypes.byref(size))
            or Path(buffer.value) != staged.parent / _EXE
        ):
            raise UpdateError("The update request did not originate from this application.")
        (staged / "waiting").touch(exist_ok=False)
        if _winapi.WaitForSingleObject(handle, 120_000) != _winapi.WAIT_OBJECT_0:
            raise UpdateError("Timed out waiting for the original program to exit.")
    finally:
        _winapi.CloseHandle(handle)


def _instance_handle(root: Path, *, exclusive: bool, replacement: bool = False) -> int:
    """Keep a named event open per running app. Windows closes handles even after a crash.

    After waiting for the parent, the helper must be the first holder. New launches are
    refused while the helper owns the signalled event, except for its verified successor.
    """
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    create = api.CreateEventW
    create.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p)
    create.restype = ctypes.c_void_p
    identity = hashlib.sha256(os.fsencode(os.path.normcase(root))).hexdigest()
    ctypes.set_last_error(0)
    handle = create(None, True, exclusive, "Global\\JV-Curve-Analyzer-" + identity)
    exists = ctypes.get_last_error() == 183
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if exists and (
        exclusive
        or (not replacement and api.WaitForSingleObject(ctypes.c_void_p(handle), 0) != 258)
    ):
        api.CloseHandle(ctypes.c_void_p(handle))
        raise UpdateError("Close other instances of J-V Curve Analyzer before updating.")
    return int(handle)


def register_running_app() -> None:
    """An intentionally process-lifetime handle also protects shutdown of loaded Qt DLLs."""
    _instance_handle(
        Path(sys.executable).parent,
        exclusive=False,
        replacement=bool(_STAGE.fullmatch(os.environ.get(_READY_ENV, ""))),
    )


def _release_exclusive(handle: int) -> None:
    api = ctypes.WinDLL("kernel32")
    api.ResetEvent(ctypes.c_void_p(handle))
    api.CloseHandle(ctypes.c_void_p(handle))


def run_update_helper(arguments: list[str]) -> int:
    """Private frozen entry point. No user-supplied target path or shell command is accepted."""
    helper = Path(sys.executable).parent
    staged = helper.parent
    if (
        sys.platform != "win32"
        or not getattr(sys, "frozen", False)
        or helper.name != "helper"
        or not _STAGE.fullmatch(staged.name)
        or len(arguments) != 2
        or not re.fullmatch(r"[0-9]{1,10}", arguments[0])
        or int(arguments[0]) != os.getppid()
        or not re.fullmatch(r"[a-f0-9]{64}", arguments[1])
    ):
        return 2
    parent_exited = False
    exclusive: int | None = None
    original: str | None = None
    try:
        _guard(helper)
        old_version = _check_binary(staged.parent / _EXE, None)
        if tuple(map(int, old_version.split("."))) >= tuple(map(int, __version__.split("."))):
            raise UpdateError("The update helper must be newer than the installed program.")
        _wait_for_parent(staged, int(arguments[0]))
        parent_exited = True
        exclusive = _instance_handle(staged.parent, exclusive=True)
        _check_launch_directory(staged.parent)
        _verify_installation(staged.parent)
        original = _fingerprint(staged.parent, managed=True)
        if _fingerprint(helper) != arguments[1]:
            raise UpdateError("The helper no longer matches the verified package.")
        _check_binary(helper / _EXE, __version__)
        _replace_and_restart(staged, arguments[1])
        # A failed cleanup signal must never start a second copy after a successful update.
        try:
            (staged / "complete").touch(exist_ok=False)
        except OSError:
            pass
        return 0
    except Exception as exc:
        if parent_exited:
            if exclusive is not None and original is not None:
                try:
                    _check_launch_directory(staged.parent)
                    if _fingerprint(staged.parent, managed=True) == original:
                        # The restored version reports the rollback from its visible window.
                        # A native blocking dialog here would prevent automatic restart.
                        (staged / "rollback").touch(exist_ok=False)
                        _spawn(staged.parent, session=staged.name, token=uuid4().hex)
                        (staged / "complete").touch(exist_ok=False)
                        return 1
                except OSError, UpdateError:
                    pass
            message = f"The update could not be completed.\n{exc}"
            ctypes.WinDLL("user32").MessageBoxW(None, message, "J-V Curve Analyzer", 0x10)
        return 1
    finally:
        if exclusive is not None:
            _release_exclusive(exclusive)


def _cleanup_helper(staged: Path, marker_name: str = "started") -> None:
    # Only the restarted app can remove the helper once Windows releases its loaded DLLs.
    for _ in range(120):
        time.sleep(0.25)
        try:
            if (staged / "complete").is_file():
                break
        except OSError:
            return
    else:
        return
    try:
        _guard(staged)
        allowed = {"waiting", marker_name, "complete", "helper", "app", "rollback"}
        if any(entry.name not in allowed for entry in staged.iterdir()):
            return
        _verify_installation(staged / "helper")
        _guard(staged / "app")
        if any((staged / "app").iterdir()):
            _verify_installation(staged / "app")
        for path in (staged / "app", staged / "helper"):
            if any(entry.name not in _MANAGED for entry in path.iterdir()):
                return
        for marker in allowed - {"app", "helper"}:
            path = staged / marker
            if path.exists():
                _guard_entry(path)
                if not path.is_file() or path.stat().st_size:
                    return
    except OSError, UpdateError, UnicodeError:
        return
    for _ in range(40):
        try:
            _remove_scratch(staged)
            return
        except OSError:
            time.sleep(0.25)


def signal_update_ready() -> None:
    """Called once after the replacement application's main window is initialized."""
    name = os.environ.pop(_READY_ENV, "")
    token = os.environ.pop(_TOKEN_ENV, "")
    if (
        not getattr(sys, "frozen", False)
        or not _STAGE.fullmatch(name)
        or not re.fullmatch("[0-9a-f]{32}", token)
    ):
        return
    staged = Path(sys.executable).parent / name
    _guard(staged)
    if not (staged / "waiting").is_file():
        return
    rolled_back = (staged / "rollback").is_file()
    marker = f"started-{token}"
    (staged / marker).touch(exist_ok=False)
    Thread(
        target=_cleanup_helper, args=(staged, marker), name="update-cleanup", daemon=True
    ).start()
    if rolled_back:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.warning(
            None,
            "Update rolled back",
            "The update could not start. Your previous version has been restored.",
        )
