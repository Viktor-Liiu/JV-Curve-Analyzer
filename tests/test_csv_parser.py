from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from jv_curve_analyzer.core.csv_parser import parse_csv
from jv_curve_analyzer.core.exceptions import CSVParseError


def test_valid_csv_preserves_acquisition_order_and_float64(tmp_path: Path) -> None:
    path = tmp_path / "curve.csv"
    path.write_text(
        "V (V),I (A)\r\n-0.2,0.001\r\n\r\n-0.1,0.0008\r\n0,0.0002\r\n",
        encoding="utf-8",
    )

    curve = parse_csv(path)

    assert curve.voltage_v.tolist() == [-0.2, -0.1, 0.0]
    assert curve.current_a.tolist() == [0.001, 0.0008, 0.0002]
    assert curve.voltage_v.dtype == np.float64
    assert curve.current_a.dtype == np.float64
    assert curve.total_rows == 3
    assert curve.invalid_rows == 0
    assert len(curve.source_sha256) == 64


def test_utf8_bom_and_uppercase_csv_extension_are_supported(tmp_path: Path) -> None:
    path = tmp_path / "curve.CSV"
    path.write_text(
        "V (V),I (A)\n-0.2,0.001\n-0.1,0.0008\n0,0.0002\n",
        encoding="utf-8-sig",
    )

    curve = parse_csv(path)

    assert curve.voltage_v.size == 3
    assert not curve.warnings


def test_missing_required_column_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "curve.csv"
    path.write_text("Voltage,Current\n-0.1,0.001\n", encoding="utf-8")

    with pytest.raises(CSVParseError, match="Missing required column") as captured:
        parse_csv(path)

    assert captured.value.code == "missing_columns"


def test_empty_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    path.write_text("", encoding="utf-8")

    with pytest.raises(CSVParseError) as captured:
        parse_csv(path)

    assert captured.value.code == "empty_file"


def test_non_numeric_nan_and_infinite_rows_are_reported(tmp_path: Path) -> None:
    path = tmp_path / "curve.csv"
    path.write_text(
        "V (V),I (A)\n"
        "-0.3,0.001\n"
        "bad,0.0009\n"
        "-0.2,nan\n"
        "-0.1,inf\n"
        "0,0.0008\n"
        "0.1,0.0006\n",
        encoding="utf-8",
    )

    curve = parse_csv(path)

    assert curve.voltage_v.tolist() == [-0.3, 0.0, 0.1]
    assert curve.invalid_rows == 3
    assert curve.warnings[0].code == "nonfinite_rows"
    assert curve.warnings[0].affected_rows == 3


def test_file_without_enough_valid_points_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "curve.csv"
    path.write_text(
        "V (V),I (A)\n-0.1,0.001\n0,0.0008\nbad,0.0006\n",
        encoding="utf-8",
    )

    with pytest.raises(CSVParseError) as captured:
        parse_csv(path)

    assert captured.value.code == "too_few_points"
    assert captured.value.warnings


def test_missing_file_and_unsupported_extension_are_structured(tmp_path: Path) -> None:
    with pytest.raises(CSVParseError) as missing:
        parse_csv(tmp_path / "missing.csv")
    assert missing.value.code == "file_not_found"

    path = tmp_path / "curve.txt"
    path.write_text("V (V),I (A)\n0,1\n", encoding="utf-8")
    with pytest.raises(CSVParseError) as extension:
        parse_csv(path)
    assert extension.value.code == "unsupported_extension"


def test_invalid_utf8_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "curve.csv"
    path.write_bytes(b"V (V),I (A)\n0,1\n\xff\xfe")

    with pytest.raises(CSVParseError) as captured:
        parse_csv(path)

    assert captured.value.code == "encoding_error"


def test_header_csv_error_is_wrapped_as_structured_read_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "curve.csv"
    path.write_text("V (V),I (A)\n0,1\n0.1,0.5\n0.2,0\n", encoding="utf-8")

    def fail_reader(_rows):  # type: ignore[no-untyped-def]
        raise csv.Error("header field is too large")

    monkeypatch.setattr("jv_curve_analyzer.core.csv_parser.csv.reader", fail_reader)

    with pytest.raises(CSVParseError) as captured:
        parse_csv(path)

    assert captured.value.code == "read_error"
    assert isinstance(captured.value.__cause__, csv.Error)


def test_header_only_and_entirely_invalid_files_are_rejected(tmp_path: Path) -> None:
    header_only = tmp_path / "header.csv"
    header_only.write_text("V (V),I (A)\n", encoding="utf-8")
    with pytest.raises(CSVParseError) as header_error:
        parse_csv(header_only)
    assert header_error.value.code == "too_few_points"

    invalid = tmp_path / "invalid.csv"
    invalid.write_text("V (V),I (A)\nbad,nan\ninf,nope\n", encoding="utf-8")
    with pytest.raises(CSVParseError) as invalid_error:
        parse_csv(invalid)
    assert invalid_error.value.code == "too_few_points"


def test_headers_are_case_sensitive_and_duplicates_are_rejected(tmp_path: Path) -> None:
    wrong_case = tmp_path / "case.csv"
    wrong_case.write_text("v (v),i (a)\n0,1\n0.1,0.5\n0.2,0\n", encoding="utf-8")
    with pytest.raises(CSVParseError) as case_error:
        parse_csv(wrong_case)
    assert case_error.value.code == "missing_columns"

    duplicate = tmp_path / "duplicate.csv"
    duplicate.write_text(
        "V (V),V (V),I (A)\n0,0,1\n0.1,0.1,0.5\n0.2,0.2,0\n",
        encoding="utf-8",
    )
    with pytest.raises(CSVParseError) as duplicate_error:
        parse_csv(duplicate)
    assert duplicate_error.value.code == "duplicate_columns"


def test_parse_does_not_modify_source_file(tmp_path: Path) -> None:
    path = tmp_path / "curve.csv"
    path.write_text(
        "V (V),I (A)\n-0.2,0.001\n-0.1,0.0008\n0,0.0002\n",
        encoding="utf-8",
    )
    before_bytes = path.read_bytes()
    before_stat = path.stat()

    parse_csv(path)

    after_stat = path.stat()
    assert path.read_bytes() == before_bytes
    assert after_stat.st_size == before_stat.st_size
    assert after_stat.st_mtime_ns == before_stat.st_mtime_ns


@pytest.mark.parametrize("first_column", [("0", "1", "2"), ("-0.3", "-0.2", "-0.1")])
def test_surplus_fields_cannot_shift_measurement_columns(
    tmp_path: Path, first_column: tuple[str, ...]
) -> None:
    path = tmp_path / "shifted.csv"
    path.write_text(
        "V (V),I (A)\n" + "".join(f"{v},0.001,7\n" for v in first_column), encoding="utf-8"
    )
    with pytest.raises(CSVParseError) as error:
        parse_csv(path)
    assert error.value.code == "inconsistent_columns"


def test_embedded_nul_cannot_truncate_a_measurement(tmp_path: Path) -> None:
    path = tmp_path / "nul.csv"
    path.write_bytes(b"V (V),I (A)\n0,0.001\x0098\n-0.2,0.0005\n-0.3,0\n")
    with pytest.raises(CSVParseError) as error:
        parse_csv(path)
    assert error.value.code == "embedded_nul"


def test_named_extra_columns_remain_supported(tmp_path: Path) -> None:
    path = tmp_path / "extra.csv"
    path.write_text(
        "Sample,V (V),I (A),Note\n1,0,0.001,a\n2,-0.2,0.0005,b\n3,-0.3,0,c\n",
        encoding="utf-8",
    )
    raw = parse_csv(path)
    assert raw.voltage_v.tolist() == [0.0, -0.2, -0.3]
    assert raw.current_a.tolist() == [0.001, 0.0005, 0.0]


def test_inline_comments_and_quoted_optional_fields_do_not_shift_data(tmp_path: Path) -> None:
    path = tmp_path / "comments.csv"
    path.write_text(
        "# instrument, column order\nV (V),Note,I (A)\n"
        '0,"sample, one",0.001# note,with commas\n'
        '-0.2,"sample, two",0.0005\n'
        '-0.3,"sample, three",0\n',
        encoding="utf-8",
    )
    raw = parse_csv(path)
    assert raw.voltage_v.tolist() == [0.0, -0.2, -0.3]
    assert raw.current_a.tolist() == [0.001, 0.0005, 0.0]
