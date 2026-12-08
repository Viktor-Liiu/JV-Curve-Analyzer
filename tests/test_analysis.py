from __future__ import annotations

from pathlib import Path

import pytest

import jv_curve_analyzer.core.analysis as analysis_module
from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisStatus


def test_analysis_record_binds_parser_metrics_qc_and_paths() -> None:
    fixture = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"

    record = analyze_file(fixture, pixel_area_cm2=0.049, root_folder=fixture.parent)

    assert record.absolute_path == fixture.resolve()
    assert record.relative_path == Path("Synthetic Cell 1.csv")
    assert record.display_name == "Synthetic Cell 1.csv"
    assert record.status is AnalysisStatus.WARNING
    assert record.is_plottable
    assert record.semantic_scan_direction == "reverse"
    assert record.scan_order == "DECREASING"
    assert record.pce_percent is not None
    assert record.qc_report is not None
    assert record.qc_report.issue_codes == ("QC_SUSTAINED_STEEP_SLOPE",)


def test_parse_failure_becomes_visible_invalid_record(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_text("Voltage,Current\n0,1\n", encoding="utf-8")

    record = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)

    assert record.status is AnalysisStatus.INVALID
    assert not record.is_plottable
    assert record.curve is None
    assert record.metrics is None
    assert "Missing required column" in record.errors[0]
    assert record.relative_path == Path("bad.csv")


def test_semantic_reverse_is_independent_of_increasing_acquisition_order(tmp_path: Path) -> None:
    path = tmp_path / "increasing.csv"
    area = 0.05
    points = [(0.0, 20.0), (0.2, 19.0), (0.4, 17.0), (0.6, 12.0), (0.8, 0.0), (0.9, -2.0)]
    lines = ["V (V),I (A)"]
    lines.extend(f"{-voltage},{density * area / 1000.0}" for voltage, density in points)
    path.write_text("\n".join(lines), encoding="utf-8")

    record = analyze_file(path, pixel_area_cm2=area, root_folder=tmp_path)

    assert record.semantic_scan_direction == "reverse"
    assert record.scan_order == "INCREASING"


def test_finite_extreme_conversion_returns_visible_invalid_record(tmp_path: Path) -> None:
    path = tmp_path / "extreme.csv"
    path.write_text(
        "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n",
        encoding="utf-8",
    )

    record = analyze_file(path, pixel_area_cm2=5e-324, root_folder=tmp_path)

    assert record.status is AnalysisStatus.INVALID
    assert record.curve is None
    assert record.metrics is None
    assert "non-finite" in record.errors[0]


def test_source_changed_during_parse_is_not_returned_as_a_valid_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "changing.csv"
    initial = "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n"
    path.write_text(initial, encoding="utf-8")
    original_parse = analysis_module.parse_csv

    def parse_then_change(file_path: str | Path):  # type: ignore[no-untyped-def]
        raw = original_parse(file_path)
        Path(file_path).write_text(initial + "-1.0,-0.0002\n", encoding="utf-8")
        return raw

    monkeypatch.setattr(analysis_module, "parse_csv", parse_then_change)

    record = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)

    assert record.status is AnalysisStatus.INVALID
    assert record.curve is None
    assert record.metrics is None
    assert record.errors == (
        "Source file changed during analysis; retry after writing is complete.",
    )
