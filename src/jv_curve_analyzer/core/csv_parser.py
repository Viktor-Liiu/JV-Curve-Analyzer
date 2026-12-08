"""Strict fixed-profile J-V CSV parser."""

from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

import numpy as np
import pandas as pd

from jv_curve_analyzer.core.exceptions import CSVParseError
from jv_curve_analyzer.core.measurement_profile import (
    MINIMUM_VALID_POINTS,
    REQUIRED_CURRENT_COLUMN,
    REQUIRED_VOLTAGE_COLUMN,
)
from jv_curve_analyzer.core.models import ParseWarning, RawCurve, readonly_float64


def parse_csv(file_path: str | Path) -> RawCurve:
    """Parse one CSV using the exact version-0.1.0 schema.

    Blank lines are ignored. Rows whose required values are non-numeric, NaN, or infinite are
    reported and omitted, matching the Lab Tracker's valid-pair behavior while fixing its infinity
    accounting gap. The file is rejected when fewer than three valid pairs remain.
    """
    path = Path(file_path)
    if path.suffix.casefold() != ".csv":
        raise CSVParseError(
            "unsupported_extension",
            f"Unsupported file extension '{path.suffix}'. Expected a CSV file.",
            path=path,
        )
    if not path.is_file():
        raise CSVParseError("file_not_found", f"File was not found: {path}", path=path)

    try:
        # Parse one immutable byte snapshot.  Reading the header and dataframe through
        # separate file handles could otherwise combine two source versions while an
        # instrument or copy operation is still updating the CSV.
        source_bytes = path.read_bytes()
        # The C parser silently truncates a field at its first NUL byte.
        if b"\x00" in source_bytes:
            raise CSVParseError(
                "embedded_nul",
                "The CSV contains a NUL byte. Check the file encoding or source data.",
                path=path,
            )
        header_columns = _read_header_columns(source_bytes, path)
        frame = pd.read_csv(
            io.BytesIO(source_bytes),
            sep=",",
            index_col=False,
            encoding="utf-8-sig",
            skip_blank_lines=True,
            comment="#",
        )
    except pd.errors.EmptyDataError as error:
        raise CSVParseError("empty_file", "The CSV file is empty.", path=path) from error
    except UnicodeDecodeError as error:
        raise CSVParseError(
            "encoding_error",
            "The CSV file is not valid UTF-8 or UTF-8 with BOM.",
            path=path,
        ) from error
    except (pd.errors.ParserError, csv.Error, OSError) as error:
        raise CSVParseError(
            "read_error",
            f"Could not read CSV data: {error}",
            path=path,
        ) from error

    duplicate_required = [
        column
        for column in (REQUIRED_VOLTAGE_COLUMN, REQUIRED_CURRENT_COLUMN)
        if header_columns.count(column) > 1
    ]
    if duplicate_required:
        names = ", ".join(duplicate_required)
        raise CSVParseError(
            "duplicate_columns",
            f"Duplicate required column(s): {names}.",
            path=path,
        )

    columns = [str(column) for column in frame.columns]
    missing = [
        column
        for column in (REQUIRED_VOLTAGE_COLUMN, REQUIRED_CURRENT_COLUMN)
        if column not in columns
    ]
    if missing:
        names = ", ".join(missing)
        raise CSVParseError(
            "missing_columns",
            f"Missing required column(s): {names}.",
            path=path,
        )

    total_rows = len(frame.index)
    voltage = pd.to_numeric(frame[REQUIRED_VOLTAGE_COLUMN], errors="coerce").to_numpy(
        dtype=np.float64
    )
    current = pd.to_numeric(frame[REQUIRED_CURRENT_COLUMN], errors="coerce").to_numpy(
        dtype=np.float64
    )
    finite_mask = np.isfinite(voltage) & np.isfinite(current)
    invalid_rows = int((~finite_mask).sum())
    warnings: tuple[ParseWarning, ...] = ()
    if invalid_rows:
        warnings = (
            ParseWarning(
                "nonfinite_rows",
                (
                    f"Ignored {invalid_rows} row(s) with non-numeric, NaN, "
                    "or infinite required values."
                ),
                invalid_rows,
            ),
        )

    valid_voltage = voltage[finite_mask]
    valid_current = current[finite_mask]
    valid_count = int(valid_voltage.size)
    if valid_count < MINIMUM_VALID_POINTS:
        raise CSVParseError(
            "too_few_points",
            (
                f"Too few valid numeric J-V points: found {valid_count}, "
                f"require at least {MINIMUM_VALID_POINTS}."
            ),
            path=path,
            warnings=tuple(warning.message for warning in warnings),
        )

    return RawCurve(
        voltage_v=readonly_float64(valid_voltage),
        current_a=readonly_float64(valid_current),
        total_rows=total_rows,
        invalid_rows=invalid_rows,
        warnings=warnings,
        source_sha256=hashlib.sha256(source_bytes).hexdigest(),
    )


def _read_header_columns(source_bytes: bytes, path: Path) -> list[str]:
    with io.TextIOWrapper(
        io.BytesIO(source_bytes),
        encoding="utf-8-sig",
        newline="",
    ) as handle:
        lines = (line for line in handle if line.strip() and not line.lstrip().startswith("#"))
        rows = csv.reader(lines)
        header = next(rows, [])
        first_row = next(rows, [])
        # With surplus fields on the first data row pandas can silently infer
        # an index, shifting both measurements. Later overlong rows already
        # raise ParserError. Preserve trailing comments that contain commas.
        if len(first_row) > len(header) and not any(
            "#" in field for field in first_row[: len(header)]
        ):
            raise CSVParseError(
                "inconsistent_columns",
                "Data rows contain more fields than the CSV header. Check the delimiters.",
                path=path,
            )
        return header
