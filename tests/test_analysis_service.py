from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import pytest

import jv_curve_analyzer.core.analysis as analysis_module
import jv_curve_analyzer.services.analysis_service as analysis_service_module
from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.services.analysis_service import (
    AnalysisCancelled,
    AnalysisService,
    summarize_records,
)


def test_service_reuses_exact_record_and_reanalyzes_changed_inputs(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")
    calls: list[Path] = []

    def counting_analyzer(
        file_path: str | Path,
        *,
        pixel_area_cm2: float,
        root_folder: str | Path | None = None,
    ) -> AnalysisRecord:
        calls.append(Path(file_path))
        return analyze_file(
            file_path,
            pixel_area_cm2=pixel_area_cm2,
            root_folder=root_folder,
        )

    service = AnalysisService(analyzer=counting_analyzer)
    first = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    second = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)

    assert second is first
    assert len(calls) == 1

    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    changed = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    area_changed = service.analyze_path(path, pixel_area_cm2=0.05, root_folder=tmp_path)

    assert changed is not first
    assert area_changed is not changed
    assert len(calls) == 3


def test_area_change_reuses_raw_parse_and_preserves_structured_warnings(
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    path = _write_curve(tmp_path / "curve.csv")
    path.write_text(path.read_text(encoding="utf-8") + "bad,nan\n", encoding="utf-8")
    original_parse = analysis_module.parse_csv
    parse_calls: list[Path] = []

    def counting_parse(file_path: str | Path):  # type: ignore[no-untyped-def]
        parse_calls.append(Path(file_path))
        return original_parse(file_path)

    monkeypatch.setattr(analysis_module, "parse_csv", counting_parse)
    service = AnalysisService()

    first = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    area_changed = service.analyze_path(path, pixel_area_cm2=0.05, root_folder=tmp_path)

    assert parse_calls == [path.resolve()]
    assert first.parse_warnings == area_changed.parse_warnings
    assert first.parse_warnings[0].code == "nonfinite_rows"
    assert first.parse_warnings[0].affected_rows == 1
    assert first.curve is not None and area_changed.curve is not None
    assert first.curve.raw_voltage_v.tolist() == area_changed.curve.raw_voltage_v.tolist()
    assert first.pce_percent is not None and area_changed.pce_percent is not None
    assert first.pce_percent != area_changed.pce_percent


def test_parser_or_transient_invalid_record_is_retried(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")
    good = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    transient = replace(
        good,
        status=AnalysisStatus.INVALID,
        curve=None,
        metrics=None,
        qc_report=None,
        errors=("Temporary read failure",),
    )
    calls = 0

    def flaky_analyzer(
        file_path: str | Path,
        *,
        pixel_area_cm2: float,
        root_folder: str | Path | None = None,
    ) -> AnalysisRecord:
        nonlocal calls
        calls += 1
        return transient if calls == 1 else good

    service = AnalysisService(analyzer=flaky_analyzer)

    first = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    recovered = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)

    assert first is transient
    assert recovered is good
    assert calls == 2


def test_folder_analysis_does_not_probe_unrelated_historical_cache_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    historical = tmp_path / "historical"
    active = tmp_path / "active"
    historical_path = _write_curve(historical / "old.csv")
    _write_curve(active / "current.csv")
    service = AnalysisService()
    service.analyze_folder(historical, pixel_area_cm2=0.049)

    def fail_global_probe() -> int:
        raise AssertionError(f"active scan probed historical cache path {historical_path}")

    monkeypatch.setattr(service.cache, "invalidate_missing", fail_global_probe)

    records = service.analyze_folder(active, pixel_area_cm2=0.049)

    assert [record.absolute_path for record in records] == [(active / "current.csv").resolve()]


def test_raw_cache_recalculation_reparses_if_source_changes_during_processing(
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    path = _write_curve(tmp_path / "curve.csv")
    service = AnalysisService()
    first = service.analyze_path(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    original_recalculate = analysis_service_module.analyze_parsed_curve
    changed_source = (
        "V (V),I (A)\n" "0,0.002\n-0.2,0.0018\n-0.5,0.0012\n" "-0.8,0\n-0.9,-0.0002\n-1.0,-0.0004\n"
    )

    def recalculate_then_change(*args, **kwargs):  # type: ignore[no-untyped-def]
        stale = original_recalculate(*args, **kwargs)
        path.write_text(changed_source, encoding="utf-8")
        return stale

    monkeypatch.setattr(
        analysis_service_module,
        "analyze_parsed_curve",
        recalculate_then_change,
    )

    refreshed = service.analyze_path(path, pixel_area_cm2=0.05, root_folder=tmp_path)

    assert first.point_count == 5
    assert refreshed.point_count == 6
    assert refreshed.curve is not None
    assert refreshed.curve.raw_current_a[0] == 0.002
    assert refreshed.file_size == path.stat().st_size


def test_batch_isolates_unexpected_failure_and_reports_progress(tmp_path: Path, caplog) -> None:
    good = _write_curve(tmp_path / "good.csv")
    broken = _write_curve(tmp_path / "broken.csv")

    def sometimes_fails(
        file_path: str | Path,
        *,
        pixel_area_cm2: float,
        root_folder: str | Path | None = None,
    ) -> AnalysisRecord:
        if Path(file_path).name == "broken.csv":
            raise RuntimeError("simulated engine failure")
        return analyze_file(
            file_path,
            pixel_area_cm2=pixel_area_cm2,
            root_folder=root_folder,
        )

    progress: list[tuple[int, int, str]] = []
    records = AnalysisService(analyzer=sometimes_fails).analyze_paths(
        [good, broken],
        pixel_area_cm2=0.049,
        root_folder=tmp_path,
        progress_callback=lambda completed, total, record: progress.append(
            (completed, total, record.display_name)
        ),
    )

    assert len(records) == 2
    assert records[0].status is not AnalysisStatus.INVALID
    assert records[1].status is AnalysisStatus.INVALID
    assert "RuntimeError" in records[1].errors[0]
    assert progress == [(1, 2, "good.csv"), (2, 2, "broken.csv")]
    assert "Unexpected analysis failure" in caplog.text


def test_batch_cancellation_is_not_converted_to_an_invalid_record(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")

    with pytest.raises(AnalysisCancelled):
        AnalysisService().analyze_paths(
            (path,),
            pixel_area_cm2=0.049,
            root_folder=tmp_path,
            cancel_requested=lambda: True,
        )


def test_folder_batch_handles_recursion_natural_order_and_export_exclusions(
    tmp_path: Path,
) -> None:
    _write_curve(tmp_path / "Pixel 10.csv")
    _write_curve(tmp_path / "Pixel 2.csv")
    _write_curve(tmp_path / "nested" / "Pixel 1.csv")
    _write_curve(tmp_path / "jv_analysis_results.csv")
    _write_curve(tmp_path / "jv_analysis_results_20260719.csv")

    service = AnalysisService()
    direct = service.analyze_folder(tmp_path, pixel_area_cm2=0.049)
    recursive = service.analyze_folder(
        tmp_path,
        pixel_area_cm2=0.049,
        include_subfolders=True,
    )

    assert [record.display_name for record in direct] == ["Pixel 2.csv", "Pixel 10.csv"]
    assert [record.relative_path.as_posix() for record in recursive] == [
        "nested/Pixel 1.csv",
        "Pixel 2.csv",
        "Pixel 10.csv",
    ]


def test_folder_discovery_logs_root_recursion_and_count(tmp_path: Path, caplog) -> None:  # type: ignore[no-untyped-def]
    _write_curve(tmp_path / "Pixel 1.csv")
    _write_curve(tmp_path / "nested" / "Pixel 2.csv")
    caplog.set_level(logging.INFO, logger="jv_curve_analyzer.services.analysis_service")

    AnalysisService().analyze_folder(
        tmp_path,
        pixel_area_cm2=0.049,
        include_subfolders=True,
    )

    assert (
        f"Folder discovery: root={tmp_path.resolve()} include_subfolders=True discovered_csv=2"
        in caplog.text
    )


def test_folder_batch_applies_unique_duplicate_labels_and_summary(tmp_path: Path) -> None:
    _write_curve(tmp_path / "Sample 01" / "Pixel 1.csv")
    _write_curve(tmp_path / "Sample 02" / "Pixel 1.csv")
    invalid = tmp_path / "bad.csv"
    invalid.write_text("wrong,columns\n1,2\n", encoding="utf-8")

    records = AnalysisService().analyze_folder(
        tmp_path,
        pixel_area_cm2=0.049,
        include_subfolders=True,
    )
    summary = summarize_records(records)

    assert {
        record.display_name for record in records if record.absolute_path.name == "Pixel 1.csv"
    } == {
        "Sample 01\\Pixel 1.csv",
        "Sample 02\\Pixel 1.csv",
    }
    assert summary.processed == 3
    assert summary.invalid == 1
    assert summary.valid + summary.warnings + summary.invalid == summary.processed


def _write_curve(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n",
        encoding="utf-8",
    )
    return path
