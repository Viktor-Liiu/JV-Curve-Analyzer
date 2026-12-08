"""Pure row preparation and durable CSV export for analyzed J-V records."""

from __future__ import annotations

import csv
import hashlib
import math
import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.natural_sort import natural_sort_key
from jv_curve_analyzer.services.folder_scanner import (
    ANALYSIS_EXPORT_CSV_HEADERS,
    RESULT_EXPORT_NAME,
    is_analysis_export_csv,
)
from jv_curve_analyzer.services.performance_monitor import measure_performance

DEFAULT_CSV_FILENAME = RESULT_EXPORT_NAME

CSV_HEADERS = ANALYSIS_EXPORT_CSV_HEADERS

CancelRequested = Callable[[], bool]


class CsvExportCancelled(RuntimeError):
    """Cooperative cancellation reached a safe CSV-export boundary."""


@dataclass(frozen=True, slots=True)
class CsvTargetSnapshot:
    """Identity and content fingerprint for one existing export target."""

    device: int
    inode: int
    size: int
    modification_time_ns: int
    sha256: str


class CsvExportExistsError(FileExistsError):
    """A no-clobber export found a target that requires GUI confirmation."""

    def __init__(self, target: Path, snapshot: CsvTargetSnapshot) -> None:
        super().__init__(f"Export file already exists: {target}")
        self.target = target
        self.snapshot = snapshot


class CsvExportTargetChangedError(FileExistsError):
    """The confirmed CSV target changed before atomic publication."""


def prepare_csv_rows(records: Iterable[AnalysisRecord]) -> tuple[dict[str, str], ...]:
    """Return every record in deterministic natural relative-path order.

    This function deliberately does not accept table or selection state. Export order and scope
    therefore remain independent of the results proxy model.
    """
    ordered_records = sorted(
        records,
        key=lambda record: (
            natural_sort_key(PureWindowsPath(record.relative_path)),
            natural_sort_key(PureWindowsPath(record.absolute_path)),
        ),
    )
    return tuple(_record_row(record) for record in ordered_records)


def export_analysis_records_csv(
    records: Iterable[AnalysisRecord],
    output_path: str | Path,
    *,
    overwrite: bool = False,
    expected_target: CsvTargetSnapshot | None = None,
    cancel_requested: CancelRequested | None = None,
) -> Path:
    """Write all supplied records as an Excel-compatible UTF-8-BOM CSV.

    Existing files are refused unless they have the exact analyzer-export header and the caller has
    already obtained overwrite confirmation. The completed export replaces the destination only
    after the full temporary file has been written successfully.
    """
    _raise_if_cancelled(cancel_requested)
    records_tuple = tuple(records)
    _raise_if_cancelled(cancel_requested)
    target = Path(output_path).expanduser().resolve(strict=False)
    with measure_performance(
        "csv_export",
        records=len(records_tuple),
        target=target.name,
    ) as measurement:
        confirmed_target = _validate_target(target, records_tuple, overwrite=overwrite)
        if expected_target is not None and confirmed_target != expected_target:
            raise CsvExportTargetChangedError(
                "Export destination changed after overwrite confirmation; nothing was overwritten"
            )
        _raise_if_cancelled(cancel_requested)

        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8-sig",
                newline="",
                prefix=f".{target.name}.",
                suffix=".tmp",
                dir=target.parent,
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                writer = csv.DictWriter(
                    handle,
                    fieldnames=CSV_HEADERS,
                    extrasaction="raise",
                    lineterminator="\r\n",
                )
                writer.writeheader()
                for row in prepare_csv_rows(records_tuple):
                    _raise_if_cancelled(cancel_requested)
                    writer.writerow(row)
                handle.flush()
                os.fsync(handle.fileno())
                _raise_if_cancelled(cancel_requested)

            if overwrite:
                current_target = _validate_target(target, records_tuple, overwrite=True)
                if current_target != confirmed_target:
                    raise CsvExportTargetChangedError(
                        "Export destination changed while the CSV was being prepared; "
                        "nothing was overwritten"
                    )
            elif target.exists():
                raise FileExistsError(f"Export file already exists: {target}")
            # This is the critical close/cancel boundary: once the atomic
            # rename begins, the completed export is considered committed.
            _raise_if_cancelled(cancel_requested)
            if confirmed_target is not None:
                os.replace(temporary_path, target)
            else:
                # On Windows, unlike os.replace, os.rename atomically refuses a
                # destination that appeared after the final existence check.
                os.rename(temporary_path, target)
            temporary_path = None
            try:
                export_size = target.stat().st_size
            except OSError:
                pass
            else:
                measurement.add_fields(bytes=export_size)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    return target


def _record_row(record: AnalysisRecord) -> dict[str, str]:
    return {
        "File Name": _spreadsheet_text(record.relative_path.name or record.absolute_path.name),
        "Relative Path": _spreadsheet_text(str(PureWindowsPath(record.relative_path))),
        "Voc (V)": _decimal(record.voc_v),
        "Jsc (mA cm^-2)": _decimal(record.jsc_ma_cm2),
        "FF": _decimal(record.ff),
        "PCE (%)": _decimal(record.pce_percent),
        "Vmpp (V)": _decimal(record.vmpp_v),
        "Jmpp (mA cm^-2)": _decimal(record.jmpp_ma_cm2),
        "Pmax (mW cm^-2)": _decimal(record.pmax_mw_cm2),
        "Pixel Area (cm^2)": _decimal(record.pixel_area_cm2),
        "Data Points": str(record.point_count) if record.curve is not None else "",
        "Scan Direction": record.semantic_scan_direction,
        "Status": record.status.value,
        "Warnings": _messages(record),
    }


def _decimal(value: float | None) -> str:
    """Return Python's shortest round-trip decimal without consulting the process locale."""
    if value is None:
        return ""
    numeric_value = float(value)
    if not math.isfinite(numeric_value):
        return ""
    return repr(numeric_value)


def _messages(record: AnalysisRecord) -> str:
    warnings = tuple(f"Warning: {_one_line(message)}" for message in record.warnings if message)
    errors = tuple(f"Error: {_one_line(message)}" for message in record.errors if message)
    return "; ".join((*warnings, *errors))


def _one_line(message: str) -> str:
    return " ".join(message.split())


def _spreadsheet_text(value: str) -> str:
    """Prevent user-controlled path cells from becoming spreadsheet formulas."""
    if value.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def _validate_target(
    target: Path,
    records: tuple[AnalysisRecord, ...],
    *,
    overwrite: bool,
) -> CsvTargetSnapshot | None:
    if target.suffix.casefold() != ".csv":
        raise ValueError("CSV export path must use the .csv extension")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"Export directory does not exist: {target.parent}")
    if target.exists() and target.is_dir():
        raise IsADirectoryError(f"Export path is a directory: {target}")
    normalized_target = _windows_path_identity(target)
    if any(normalized_target == _windows_path_identity(record.absolute_path) for record in records):
        raise ValueError("Export path cannot overwrite a source J-V measurement file")
    if target.exists() and not overwrite:
        raise CsvExportExistsError(target, _snapshot_target(target))
    if target.exists() and not is_analysis_export_csv(target):
        raise ValueError(
            "Existing CSV is not a recognizable J-V Curve Analyzer export and will not be "
            "overwritten"
        )
    if target.exists():
        return _snapshot_target(target)
    return None


def _windows_path_identity(path: Path) -> str:
    return str(PureWindowsPath(path.resolve(strict=False))).casefold()


def _snapshot_target(path: Path) -> CsvTargetSnapshot:
    before = path.stat()
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    value = path.stat()
    before_signature = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    after_signature = (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
    if before_signature != after_signature:
        raise FileExistsError(
            "Export destination changed while it was being validated; nothing was overwritten"
        )
    return CsvTargetSnapshot(
        device=value.st_dev,
        inode=value.st_ino,
        size=value.st_size,
        modification_time_ns=value.st_mtime_ns,
        sha256=digest.hexdigest(),
    )


def _raise_if_cancelled(cancel_requested: CancelRequested | None) -> None:
    if cancel_requested is not None and cancel_requested():
        raise CsvExportCancelled("CSV export was cancelled")
