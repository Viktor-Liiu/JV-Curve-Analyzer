"""Read-only discovery and display naming for measurement CSV files."""

from __future__ import annotations

import csv
import os
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from jv_curve_analyzer.core.measurement_profile import (
    REQUIRED_CURRENT_COLUMN,
    REQUIRED_VOLTAGE_COLUMN,
)
from jv_curve_analyzer.core.natural_sort import natural_sort_key

RESULT_EXPORT_NAME = "jv_analysis_results.csv"
RESULT_EXPORT_PREFIX = "jv_analysis_results_"
ANALYSIS_EXPORT_CSV_HEADERS = (
    "File Name",
    "Relative Path",
    "Voc (V)",
    "Jsc (mA cm^-2)",
    "FF",
    "PCE (%)",
    "Vmpp (V)",
    "Jmpp (mA cm^-2)",
    "Pmax (mW cm^-2)",
    "Pixel Area (cm^2)",
    "Data Points",
    "Scan Direction",
    "Status",
    "Warnings",
)
CancellationCheck = Callable[[], None]


class FolderScanError(OSError):
    """A selected folder is invalid or could not be enumerated."""

    def __init__(self, code: str, message: str, *, path: Path) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path


@dataclass(frozen=True)
class DiscoveredCSVFile:
    """One supported file discovered beneath the selected folder."""

    absolute_path: Path
    relative_path: Path
    display_name: str


def scan_folder(
    folder: str | Path,
    *,
    include_subfolders: bool = False,
    cancellation_check: CancellationCheck | None = None,
) -> list[DiscoveredCSVFile]:
    """Discover supported CSVs and assign deterministic user-facing names."""
    root = _validated_root(folder)
    absolute_paths = _discover_from_root(
        root,
        include_subfolders=include_subfolders,
        cancellation_check=cancellation_check,
    )
    relative_paths = [path.relative_to(root) for path in absolute_paths]
    display_names = resolve_display_names(
        relative_paths,
        include_subfolders=include_subfolders,
    )
    return [
        DiscoveredCSVFile(
            absolute_path=absolute_path,
            relative_path=relative_path,
            display_name=display_names[relative_path],
        )
        for absolute_path, relative_path in zip(absolute_paths, relative_paths, strict=True)
    ]


def discover_csv_files(
    folder: str | Path,
    *,
    include_subfolders: bool = False,
    cancellation_check: CancellationCheck | None = None,
) -> list[Path]:
    """Return supported files in deterministic natural relative-path order."""
    root = _validated_root(folder)
    return _discover_from_root(
        root,
        include_subfolders=include_subfolders,
        cancellation_check=cancellation_check,
    )


def resolve_display_names(
    relative_paths: Iterable[Path],
    *,
    include_subfolders: bool,
) -> dict[Path, str]:
    """Resolve base names or the shortest practical unique relative suffix.

    Name collisions are case-insensitive to match normal Windows filesystem behavior.
    """
    paths = list(relative_paths)
    if not include_subfolders:
        return {path: path.name for path in paths}

    groups: dict[str, list[Path]] = defaultdict(list)
    for path in paths:
        groups[path.name.casefold()].append(path)

    labels: dict[Path, str] = {}
    for group in groups.values():
        if len(group) == 1:
            labels[group[0]] = group[0].name
            continue
        # Refine only colliding suffixes. Pairwise comparisons made large
        # batches of identically named pixels quadratic in the file count.
        pending = group
        depth = 2
        while pending:
            by_suffix: dict[str, list[Path]] = defaultdict(list)
            for path in pending:
                suffix = str(PureWindowsPath(*path.parts[-depth:]))
                labels[path] = suffix
                by_suffix[suffix.casefold()].append(path)
            pending = [
                path
                for matches in by_suffix.values()
                if len(matches) > 1
                for path in matches
                if len(path.parts) > depth
            ]
            depth += 1
    return labels


def is_supported_measurement_csv(path: Path) -> bool:
    """Return whether a file name is a supported non-export CSV input."""
    if path.suffix.casefold() != ".csv":
        return False
    name = path.name.casefold()
    if name == RESULT_EXPORT_NAME:
        return False
    if name.startswith(RESULT_EXPORT_PREFIX) and name.endswith(".csv"):
        return False
    header = _read_csv_header(path)
    if header is None:
        return True
    if REQUIRED_VOLTAGE_COLUMN in header and REQUIRED_CURRENT_COLUMN in header:
        return True
    # Ignore renamed box plot exports as well as the ordinary results table.
    from jv_curve_analyzer.core.box import RAW_HEADERS, STATS_HEADERS

    return header not in (ANALYSIS_EXPORT_CSV_HEADERS, tuple(RAW_HEADERS), tuple(STATS_HEADERS))


def is_analysis_export_csv(path: Path) -> bool:
    """Recognize an exact analyzer export without loading its data rows."""
    return (
        path.suffix.casefold() == ".csv" and _read_csv_header(path) == ANALYSIS_EXPORT_CSV_HEADERS
    )


def _read_csv_header(path: Path) -> tuple[str, ...] | None:
    """Read the first nonblank, non-comment CSV row, returning ``None`` on read failure."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for line in handle:
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                return tuple(next(csv.reader([line])))
    except OSError, UnicodeError, csv.Error:
        return None
    return ()


def _validated_root(folder: str | Path) -> Path:
    supplied = Path(folder)
    try:
        root = supplied.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise FolderScanError(
            "folder_not_found",
            f"Selected folder was not found: {supplied}",
            path=supplied,
        ) from error
    if not root.is_dir():
        raise FolderScanError(
            "not_a_directory",
            f"Selected path is not a directory: {root}",
            path=root,
        )
    return root


def _discover_from_root(
    root: Path,
    *,
    include_subfolders: bool,
    cancellation_check: CancellationCheck | None,
) -> list[Path]:
    _check_cancellation(cancellation_check)
    candidates: list[Path]
    if include_subfolders:
        candidates = _recursive_candidates(root, cancellation_check=cancellation_check)
    else:
        candidates = []
        try:
            for path in root.iterdir():
                _check_cancellation(cancellation_check)
                candidates.append(path)
        except OSError as error:
            raise _read_error(root, error) from error

    files: list[Path] = []
    for path in candidates:
        _check_cancellation(cancellation_check)
        if path.is_file() and is_supported_measurement_csv(path):
            files.append(path)
    return sorted(
        files,
        key=lambda path: natural_sort_key(PureWindowsPath(path.relative_to(root))),
    )


def _recursive_candidates(
    root: Path,
    *,
    cancellation_check: CancellationCheck | None,
) -> list[Path]:
    read_errors: list[OSError] = []
    visited_directories: set[tuple[object, ...]] = set()

    def record_error(error: OSError) -> None:
        read_errors.append(error)

    candidates: list[Path] = []
    try:
        for current_folder, directory_names, file_names in os.walk(
            root,
            topdown=True,
            onerror=record_error,
            followlinks=False,
        ):
            _check_cancellation(cancellation_check)
            current_path = Path(current_folder)
            try:
                identity = _directory_identity(current_path)
            except OSError as error:
                record_error(error)
                directory_names.clear()
                continue
            if identity in visited_directories:
                directory_names.clear()
                continue
            visited_directories.add(identity)

            # ``os.walk(..., followlinks=False)`` does not treat Windows junctions as
            # symbolic links.  Prune all directory links/reparse junctions explicitly
            # before os.walk descends, then retain an identity guard for other aliases.
            directory_names[:] = [
                name for name in directory_names if not _is_directory_link(current_path / name)
            ]
            for name in file_names:
                _check_cancellation(cancellation_check)
                candidates.append(current_path / name)
    except OSError as error:
        raise _read_error(root, error) from error
    if read_errors:
        first_error = read_errors[0]
        error_path = Path(first_error.filename) if first_error.filename else root
        raise _read_error(error_path, first_error) from first_error
    return candidates


def _is_directory_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _directory_identity(path: Path) -> tuple[object, ...]:
    value = path.stat()
    if value.st_ino:
        return ("inode", value.st_dev, value.st_ino)
    return ("path", os.path.normcase(os.path.abspath(path)))


def _check_cancellation(cancellation_check: CancellationCheck | None) -> None:
    if cancellation_check is not None:
        cancellation_check()


def _read_error(path: Path, error: OSError) -> FolderScanError:
    return FolderScanError(
        "directory_read_error",
        f"Could not read directory '{path}': {error}",
        path=path,
    )
