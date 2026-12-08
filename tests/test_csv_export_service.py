from __future__ import annotations

import codecs
import csv
import os
from dataclasses import replace
from pathlib import Path

import pytest

import jv_curve_analyzer.services.csv_export_service as csv_export_module
from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, MetricResults
from jv_curve_analyzer.services.csv_export_service import (
    CSV_HEADERS,
    DEFAULT_CSV_FILENAME,
    CsvExportCancelled,
    CsvExportExistsError,
    CsvExportTargetChangedError,
    export_analysis_records_csv,
    prepare_csv_rows,
)
from jv_curve_analyzer.services.folder_scanner import discover_csv_files

REFERENCE_FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_reference_record_exports_exact_columns_values_and_utf8_bom(tmp_path: Path) -> None:
    record = analyze_file(REFERENCE_FIXTURE, pixel_area_cm2=0.049)
    output = export_analysis_records_csv((record,), tmp_path / DEFAULT_CSV_FILENAME)

    assert output.read_bytes().startswith(codecs.BOM_UTF8)
    with output.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    assert tuple(reader.fieldnames or ()) == CSV_HEADERS
    assert rows == [
        {
            "File Name": "Synthetic Cell 1.csv",
            "Relative Path": "Synthetic Cell 1.csv",
            "Voc (V)": "0.786888898397",
            "Jsc (mA cm^-2)": "32.97681915581352",
            "FF": "0.7790352007778868",
            "PCE (%)": "20.215256795918368",
            "Vmpp (V)": "0.65647",
            "Jmpp (mA cm^-2)": "30.793877551020408",
            "Pmax (mW cm^-2)": "20.215256795918368",
            "Pixel Area (cm^2)": "0.049",
            "Data Points": "91",
            "Scan Direction": "reverse",
            "Status": "warning",
            "Warnings": (
                "Warning: A sustained steep region is locally continuous rather than an "
                "isolated spike"
            ),
        }
    ]


def test_invalid_record_is_included_with_blank_metrics_and_labeled_errors(
    tmp_path: Path,
) -> None:
    invalid = AnalysisRecord(
        absolute_path=tmp_path / "broken.csv",
        relative_path=Path("broken.csv"),
        display_name="broken.csv",
        pixel_area_cm2=0.049,
        status=AnalysisStatus.INVALID,
        warnings=("Skipped 2 malformed rows.\nInspect source.",),
        errors=("Missing required column: I (A)",),
    )

    row = prepare_csv_rows((invalid,))[0]

    for column in (
        "Voc (V)",
        "Jsc (mA cm^-2)",
        "FF",
        "PCE (%)",
        "Vmpp (V)",
        "Jmpp (mA cm^-2)",
        "Pmax (mW cm^-2)",
        "Data Points",
    ):
        assert row[column] == ""
    assert row["Status"] == "invalid"
    assert row["Warnings"] == (
        "Warning: Skipped 2 malformed rows. Inspect source.; "
        "Error: Missing required column: I (A)"
    )


def test_export_uses_natural_relative_path_order_not_input_or_pce_order(tmp_path: Path) -> None:
    records = (
        _record(tmp_path, Path("Batch 10/Pixel 1.csv"), pce=30.0),
        _record(tmp_path, Path("Batch 2/Pixel 10.csv"), pce=20.0),
        _record(tmp_path, Path("Batch 2/Pixel 2.csv"), pce=10.0),
    )
    assert [record.pce_percent for record in records] == [30.0, 20.0, 10.0]

    rows = prepare_csv_rows(records)

    assert [row["Relative Path"] for row in rows] == [
        r"Batch 2\Pixel 2.csv",
        r"Batch 2\Pixel 10.csv",
        r"Batch 10\Pixel 1.csv",
    ]
    assert [row["PCE (%)"] for row in rows] == ["10.0", "20.0", "30.0"]


def test_export_neutralizes_formula_like_filenames_without_changing_numbers(
    tmp_path: Path,
) -> None:
    record = _record(tmp_path, Path("=2+3.csv"), pce=20.0)

    row = prepare_csv_rows((record,))[0]

    assert row["File Name"] == "'=2+3.csv"
    assert row["Relative Path"] == "'=2+3.csv"
    assert row["PCE (%)"] == "20.0"
    assert float(row["PCE (%)"]) == 20.0


def test_export_requires_explicit_overwrite_and_never_targets_a_source_file(
    tmp_path: Path,
) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / DEFAULT_CSV_FILENAME
    output.write_text("old export", encoding="utf-8")

    with pytest.raises(FileExistsError, match="already exists"):
        export_analysis_records_csv((record,), output)
    assert output.read_text(encoding="utf-8") == "old export"

    with pytest.raises(ValueError, match="not a recognizable"):
        export_analysis_records_csv((record,), output, overwrite=True)
    assert output.read_text(encoding="utf-8") == "old export"

    output.write_text(",".join(CSV_HEADERS) + "\r\n", encoding="utf-8")
    export_analysis_records_csv((record,), output, overwrite=True)
    assert output.read_bytes().startswith(codecs.BOM_UTF8)

    source = record.absolute_path
    source.write_text("measurement", encoding="utf-8")
    with pytest.raises(ValueError, match="source J-V measurement"):
        export_analysis_records_csv((record,), source, overwrite=True)
    assert source.read_text(encoding="utf-8") == "measurement"


def test_export_refuses_unscanned_measurement_and_unknown_csv_targets(tmp_path: Path) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    measurement = tmp_path / "nested" / "Pixel 2.csv"
    measurement.parent.mkdir()
    measurement.write_text(
        "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.8,0\n",
        encoding="utf-8",
    )
    measurement_before = measurement.read_bytes()

    with pytest.raises(ValueError, match="not a recognizable"):
        export_analysis_records_csv((record,), measurement, overwrite=True)
    assert measurement.read_bytes() == measurement_before

    unknown = tmp_path / "unrelated.csv"
    unknown.write_text("Name,Value\nkeep,me\n", encoding="utf-8")
    unknown_before = unknown.read_bytes()

    with pytest.raises(ValueError, match="not a recognizable"):
        export_analysis_records_csv((record,), unknown, overwrite=True)
    assert unknown.read_bytes() == unknown_before


@pytest.mark.skipif(os.name != "nt", reason="Windows no-replace rename semantics")
@pytest.mark.parametrize("overwrite", [False, True])
def test_new_export_does_not_overwrite_destination_created_during_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    overwrite: bool,
) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / "new-export.csv"
    original_rename = csv_export_module.os.rename

    def create_destination_then_rename(source: str | Path, destination: str | Path) -> None:
        Path(destination).write_text("concurrent file", encoding="utf-8")
        original_rename(source, destination)

    monkeypatch.setattr(csv_export_module.os, "rename", create_destination_then_rename)

    with pytest.raises(FileExistsError):
        export_analysis_records_csv((record,), output, overwrite=overwrite)

    assert output.read_text(encoding="utf-8") == "concurrent file"


def test_overwrite_refuses_destination_modified_while_export_is_prepared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / "existing-export.csv"
    output.write_text(",".join(CSV_HEADERS) + "\r\n", encoding="utf-8")
    concurrent_contents = ",".join(CSV_HEADERS) + "\r\nconcurrent,row\r\n"
    concurrent_bytes = concurrent_contents.encode("utf-8")
    original_prepare = csv_export_module.prepare_csv_rows

    def modify_destination(records):  # type: ignore[no-untyped-def]
        output.write_bytes(concurrent_bytes)
        return original_prepare(records)

    monkeypatch.setattr(csv_export_module, "prepare_csv_rows", modify_destination)

    with pytest.raises(FileExistsError, match="changed while the CSV was being prepared"):
        export_analysis_records_csv((record,), output, overwrite=True)

    assert output.read_bytes() == concurrent_bytes


def test_overwrite_refuses_target_replaced_after_confirmation(tmp_path: Path) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / "existing-export.csv"
    original_bytes = (",".join(CSV_HEADERS) + "\r\nold,row\r\n").encode("utf-8")
    replacement_bytes = (",".join(CSV_HEADERS) + "\r\nreplacement,row\r\n").encode("utf-8")
    output.write_bytes(original_bytes)

    with pytest.raises(CsvExportExistsError) as pending:
        export_analysis_records_csv((record,), output)

    output.write_bytes(replacement_bytes)
    with pytest.raises(CsvExportTargetChangedError, match="after overwrite confirmation"):
        export_analysis_records_csv(
            (record,),
            output,
            overwrite=True,
            expected_target=pending.value.snapshot,
        )

    assert output.read_bytes() == replacement_bytes


def test_overwrite_refuses_same_size_destination_rewrite_with_restored_timestamp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / "existing-export.csv"
    original_bytes = (",".join(CSV_HEADERS) + "\r\nold,row\r\n").encode("utf-8")
    concurrent_bytes = (",".join(CSV_HEADERS) + "\r\nnew,row\r\n").encode("utf-8")
    assert len(concurrent_bytes) == len(original_bytes)
    output.write_bytes(original_bytes)
    original_stat = output.stat()
    original_prepare = csv_export_module.prepare_csv_rows

    def modify_destination(records):  # type: ignore[no-untyped-def]
        output.write_bytes(concurrent_bytes)
        os.utime(
            output,
            ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns),
        )
        return original_prepare(records)

    monkeypatch.setattr(csv_export_module, "prepare_csv_rows", modify_destination)

    with pytest.raises(FileExistsError, match="changed while the CSV was being prepared"):
        export_analysis_records_csv((record,), output, overwrite=True)

    assert output.read_bytes() == concurrent_bytes


def test_export_cancellation_before_work_leaves_no_destination(tmp_path: Path) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / "cancelled-export.csv"

    with pytest.raises(CsvExportCancelled, match="cancelled"):
        export_analysis_records_csv(
            (record,),
            output,
            cancel_requested=lambda: True,
        )

    assert not output.exists()
    assert list(tmp_path.glob(f".{output.name}.*.tmp")) == []


def test_export_cancellation_at_commit_boundary_preserves_existing_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _record(tmp_path, Path("Pixel 1.csv"), pce=20.0)
    output = tmp_path / "existing-export.csv"
    original_bytes = (",".join(CSV_HEADERS) + "\r\nold,row\r\n").encode("utf-8")
    output.write_bytes(original_bytes)
    original_validate = csv_export_module._validate_target
    validation_calls = 0
    cancelled = False

    def validate_then_cancel(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal validation_calls, cancelled
        snapshot = original_validate(*args, **kwargs)
        validation_calls += 1
        if validation_calls == 2:
            cancelled = True
        return snapshot

    monkeypatch.setattr(csv_export_module, "_validate_target", validate_then_cancel)

    with pytest.raises(CsvExportCancelled, match="cancelled"):
        export_analysis_records_csv(
            (record,),
            output,
            overwrite=True,
            cancel_requested=lambda: cancelled,
        )

    assert validation_calls == 2
    assert output.read_bytes() == original_bytes
    assert list(tmp_path.glob(f".{output.name}.*.tmp")) == []


def test_renamed_analysis_export_is_ignored_by_future_folder_scans(tmp_path: Path) -> None:
    record = analyze_file(REFERENCE_FIXTURE, pixel_area_cm2=0.049)
    export_analysis_records_csv((record,), tmp_path / "custom-summary.csv")

    assert discover_csv_files(tmp_path) == []


def _record(root: Path, relative_path: Path, *, pce: float) -> AnalysisRecord:
    reference = analyze_file(REFERENCE_FIXTURE, pixel_area_cm2=0.049)
    metrics = replace(reference.metrics, pce_percent=pce) if reference.metrics is not None else None
    assert isinstance(metrics, MetricResults)
    return replace(
        reference,
        absolute_path=root / relative_path,
        relative_path=relative_path,
        display_name=relative_path.name,
        status=AnalysisStatus.VALID,
        metrics=metrics,
        warnings=(),
        errors=(),
    )
