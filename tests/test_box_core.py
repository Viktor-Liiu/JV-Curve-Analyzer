"""Box plot statistics, membership, review and untrusted project regression tests."""

from __future__ import annotations

import csv
import io
import json
import math
import os
from dataclasses import replace
from pathlib import Path

import pytest

from jv_curve_analyzer.core import box
from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.box import METRICS, RAW_HEADERS, STATS_HEADERS, BoxProject, summarize
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, MetricResults

# For 0, 1, 2, 3, 4, 100: sum(x²) = 10030 and sum(x) = 110.
SAMPLE_SD = math.sqrt((10030 - 110**2 / 6) / 5)
SAMPLE_SE = SAMPLE_SD / math.sqrt(6)
BLUE = "#0071BC"
RED = "#BE352F"
FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"
OPTIONS = {"ff_percent": False, "whisker": "p10", "axes": {"ff": {"min": 0.2, "max": 0.9}}}


def _record(
    path: Path, status: AnalysisStatus = AnalysisStatus.VALID, pce: float | None = 18.0
) -> AnalysisRecord:
    return AnalysisRecord(
        path,
        Path(path.name),
        path.name,
        0.049,
        status,
        metrics=MetricResults(0.8, 30.0, 0.75, pce, 0.6, 30.0, 18.0),
    )


def _single(path: Path) -> BoxProject:
    project = BoxProject()
    project.create_group("Control", BLUE)
    project.add([analyze_file(path, pixel_area_cm2=0.049)])
    project.assign([path], "Control")
    return project


def _csv(payload: bytes) -> list[dict[str, str]]:
    assert payload.startswith(b"\xef\xbb\xbf")
    assert payload.endswith(b"\r\n")
    rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline="")))
    assert all(None not in row and None not in row.values() for row in rows)
    return rows


@pytest.mark.parametrize(
    ("method", "low", "high"),
    [
        ("iqr", 0, 4),
        ("minmax", 0, 100),
        ("p5", 0.25, 76),
        ("p10", 0.5, 52),
        ("sd", 110 / 6 - SAMPLE_SD, 110 / 6 + SAMPLE_SD),
        ("se", 110 / 6 - SAMPLE_SE, 110 / 6 + SAMPLE_SE),
    ],
)
def test_whiskers_do_not_trim_the_original_distribution(
    method: str, low: float, high: float
) -> None:
    values = [1.0, 4.0, 100.0, 0.0, 2.0, 3.0]
    before = values.copy()
    stats = summarize(values, method)
    assert stats is not None
    assert values == before
    assert stats.n == 6
    assert stats.mean == pytest.approx(110 / 6)
    assert (stats.q1, stats.median, stats.q3, stats.iqr) == (1.25, 2.5, 3.75, 2.5)
    assert (stats.minimum, stats.maximum) == (0, 100)
    assert (stats.low, stats.high) == pytest.approx((low, high))
    assert stats.sd == pytest.approx(SAMPLE_SD)
    assert stats.se == pytest.approx(SAMPLE_SE)
    assert stats.outliers == tuple(sorted(v for v in values if v < low or v > high))


@pytest.mark.parametrize("method", box.WHISKERS)
def test_empty_singleton_and_identical_populations(method: str) -> None:
    assert summarize([], method) is None
    assert summarize([math.nan, math.inf, -math.inf], method) is None
    one = summarize([math.nan, -2.5], method)
    assert one is not None and one.n == 1 and one.mean == one.low == one.high == -2.5
    assert one.sd is None and one.se is None and one.outliers == ()
    same = summarize([0.37] * 12, method)
    assert same is not None and same.n == 12
    assert same.low == same.median == same.high == 0.37
    assert same.sd == same.se == 0 and same.outliers == ()


def test_iqr_whiskers_preserve_repeated_outliers_and_zero_iqr() -> None:
    stats = summarize([1.0] * 9 + [7.0, 7.0])
    assert stats is not None and stats.n == 11 and stats.iqr == 0
    assert stats.outliers == (7.0, 7.0) and stats.low == stats.high == 1
    with pytest.raises(ValueError, match="whisker"):
        summarize([1.0], "unknown")


def test_path_identity_group_edits_and_moves_do_not_touch_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "one/curve.csv", tmp_path / "two/curve.csv"
    alias = tmp_path / "one/ignore/../CURVE.CSV"
    project = BoxProject()
    monkeypatch.setattr(Path, "resolve", lambda *_a, **_k: pytest.fail("Filesystem lookup"))
    project.add([_record(first), _record(second)])
    project.create_group("  A  ", BLUE)
    project.create_group("B", RED)
    project.assign([first, second], "A")
    project.assign([second], "B")
    project.add([_record(alias)])
    assert list(project.items) == [first, second]
    assert project.values("A", "voc", False) == [(first, 0.8)]
    project.edit_group("A", "Ref", RED)
    project.move_group("Ref", 1)
    assert [(g.name, g.color) for g in project.groups] == [("B", RED), ("Ref", RED)]
    assert project.items[first].group == "Ref"
    project.set_included([alias], False)
    project.add([_record(first)])
    assert not project.items[first].included
    project.remove_group("Ref")
    assert project.items[first].group is None
    assert project.items[second].group == "B"
    project.assign([second], None)
    project.remove([first, first])
    assert list(project.items) == [second]
    assert project.items[second].group is None


def test_reject_invalid_groups_and_partial_assignments(tmp_path: Path) -> None:
    project = BoxProject()
    path = tmp_path / "file.csv"
    project.add([_record(path)])
    project.create_group("A", BLUE)
    for name, color in [(" a ", RED), ("", BLUE), ("B\nC", RED), ("D", "red")]:
        with pytest.raises(ValueError):
            project.create_group(name, color)
    with pytest.raises(ValueError):
        project.assign([path, tmp_path / "missing.csv"], "A")
    with pytest.raises(ValueError):
        project.assign([path], "absent")
    assert project.items[path].group is None
    with pytest.raises(ValueError):
        project.values("A", "current", False)


def test_invalid_review_and_finite_values_are_independent_per_metric(tmp_path: Path) -> None:
    warning = _record(tmp_path / "warn.csv", AnalysisStatus.WARNING)
    invalid = _record(tmp_path / "bad.csv", AnalysisStatus.INVALID, math.nan)
    assert invalid.metrics is not None
    invalid = replace(invalid, metrics=replace(invalid.metrics, ff=None, jsc_ma_cm2=math.inf))
    project = BoxProject()
    project.add([warning, invalid])
    project.create_group("A", RED)
    project.assign(list(project.items), "A")
    assert project.values("A", "voc", False) == [(warning.absolute_path, 0.8)]
    assert not project.items[invalid.absolute_path].included
    project.set_included([invalid.absolute_path], True)
    assert project.items[invalid.absolute_path].reviewed
    assert [len(project.values("A", key, False)) for key in METRICS] == [2, 1, 1, 1]
    assert project.values("A", "ff", True) == [(warning.absolute_path, 75.0)]
    assert project.values("A", "ff", False) == [(warning.absolute_path, 0.75)]
    assert invalid.status is AnalysisStatus.INVALID and warning.ff == 0.75
    project.set_included([warning.absolute_path], False)
    assert project.values("A", "pce", True) == []
    assert project.values("A", "voc", True) == [(invalid.absolute_path, 0.8)]


def test_csv_audit_rows_include_exclusions_and_empty_groups(tmp_path: Path) -> None:
    first = _record(tmp_path / "+a.csv", pce=18.12345678901234)
    excluded = _record(tmp_path / "b.csv", AnalysisStatus.WARNING, pce=40.0)
    project = BoxProject()
    project.add([first, excluded, _record(tmp_path / "other.csv")])
    project.create_group("=A", BLUE)
    project.create_group("Empty", RED)
    project.assign([first.absolute_path, excluded.absolute_path], "=A")
    project.set_included([excluded.absolute_path], False)
    raw = _csv(project.csv_bytes(OPTIONS, raw=True))
    assert tuple(raw[0]) == RAW_HEADERS and len(raw) == 3
    assert raw[0]["Group"] == "'=A" and raw[0]["File name"] == "'+a.csv"
    assert float(raw[0]["PCE (%)"]) == first.pce_percent
    assert raw[0]["FF"] == "0.75" and raw[0]["FF unit"] == "fraction"
    assert raw[1]["Included"] == "False" and raw[1]["PCE (%)"] == "40.0"
    assert raw[2]["Group"] == ""
    stats = _csv(project.csv_bytes({**OPTIONS, "ff_percent": True}, raw=False))
    assert tuple(stats[0]) == STATS_HEADERS and len(stats) == 8
    assert stats[2]["Metric"] == "FF" and stats[2]["Unit"] == "%"
    assert stats[2]["Mean"] == "75.0" and stats[2]["Whisker"] == "p10"
    assert stats[3]["N"] == "1" and stats[3]["SD"] == stats[3]["SE"] == ""
    assert float(stats[3]["Mean"]) == first.pce_percent
    assert all(row["N"] == "0" and row["Mean"] == "" for row in stats[4:])


def test_project_round_trip_reanalyzes_and_preserves_exclusions(tmp_path: Path) -> None:
    first = tmp_path / "reference.csv"
    second = tmp_path / "短曲线.csv"
    first.write_bytes(FIXTURE.read_bytes())
    second.write_text("V (V),I (A)\n0,.001\n-.4,.0005\n-.8,0\n", encoding="utf-8")
    project = _single(first)
    project.add([analyze_file(second, pixel_area_cm2=0.075)])
    project.assign([second], "Control")
    project.set_included([second], True)
    project.set_included([first], False)
    data = json.loads(project.to_json(OPTIONS))
    assert "metrics" not in data["items"][0]
    data["items"][0]["pce_percent"] = -1234
    restored, settings = BoxProject.from_json(json.dumps(data))
    assert settings == OPTIONS and restored.groups == project.groups
    assert not restored.items[first].included and not restored.items[first].reviewed
    assert restored.items[first].record.pce_percent == project.items[first].record.pce_percent
    assert restored.items[second].included and restored.items[second].reviewed
    assert restored.items[second].record.pixel_area_cm2 == 0.075
    assert restored.items[second].record.status == AnalysisStatus.INVALID
    assert restored.values("Control", "voc", False) == [(second, 0.8)]
    assert first.read_bytes() == FIXTURE.read_bytes()


@pytest.mark.parametrize("change", ["area", "source"])
def test_changed_references_require_new_review_even_after_resave(
    tmp_path: Path, change: str
) -> None:
    source = tmp_path / "source.csv"
    source.write_bytes(FIXTURE.read_bytes())
    project = _single(source)
    data = json.loads(project.to_json(OPTIONS))
    if change == "area":
        data["items"][0]["area"] = 0.098
    else:
        before = source.stat()
        source.write_bytes(source.read_bytes().replace(b"-0.845,", b"-0.846,", 1))
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert source.stat().st_size == before.st_size
    restored, _ = BoxProject.from_json(json.dumps(data))
    for _attempt in range(2):
        sample = restored.items[source]
        assert not sample.included and not sample.reviewed and sample.notice
        assert restored.values("Control", "voc", False) == []
        restored, _ = BoxProject.from_json(restored.to_json(OPTIONS))
    restored.set_included([source], True)
    reviewed, _ = BoxProject.from_json(restored.to_json(OPTIONS))
    assert reviewed.items[source].reviewed and not reviewed.items[source].notice
    assert len(reviewed.values("Control", "voc", False)) == 1
    if change == "area":
        assert reviewed.items[source].record.jsc_ma_cm2 == pytest.approx(16.48840957790676)


def test_missing_source_has_no_stale_or_overrideable_metrics(tmp_path: Path) -> None:
    source = tmp_path / "missing.csv"
    source.write_bytes(FIXTURE.read_bytes())
    project = _single(source)
    source.unlink()
    restored, _ = BoxProject.from_json(project.to_json(OPTIONS))
    sample = restored.items[source]
    assert sample.notice and not sample.included and sample.record.metrics is None
    assert sample.group == "Control"
    with pytest.raises(ValueError):
        restored.set_included([source], True)
    assert not sample.included and not sample.reviewed
    assert _csv(restored.csv_bytes(OPTIONS, raw=True))[0]["PCE (%)"] == ""


def test_project_open_does_not_probe_unc_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    data = json.loads(_single(FIXTURE).to_json({}))
    data["items"][0]["path"] = "//unreachable.invalid/share/test.csv"
    monkeypatch.setattr(Path, "lstat", lambda *_: pytest.fail("Unexpected remote metadata read"))
    monkeypatch.setattr(box, "analyze_file", lambda *_a, **_k: pytest.fail("Remote read"))
    project, _ = BoxProject.from_json(json.dumps(data))
    (sample,) = project.items.values()
    assert "Network" in sample.notice and not sample.included


def test_project_open_rejects_reparse_ancestors_before_analysis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _single(FIXTURE).to_json({})
    original = Path.lstat

    def linked_directory(path: Path) -> os.stat_result:
        if path == FIXTURE.parent:
            return os.stat_result((0o120777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        return original(path)

    monkeypatch.setattr(Path, "lstat", linked_directory)
    monkeypatch.setattr(box, "analyze_file", lambda *_a, **_k: pytest.fail("Linked read"))
    project, _ = BoxProject.from_json(data)
    assert "Linked" in project.items[FIXTURE].notice and not project.items[FIXTURE].included


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("area", True),
        ("area", 0),
        ("area", math.inf),
        ("path", "relative.csv"),
        ("path", "log.txt"),
        pytest.param("path", str(FIXTURE.with_name("9" * 5000 + ".csv")), id="huge-component"),
        pytest.param("path", str(FIXTURE.with_name("<img>.csv")), id="invalid-name"),
        ("reviewed", "false"),
        ("group", "unknown"),
        ("sha256", "invalid"),
    ],
)
def test_validate_entire_project_before_reading_sources(
    monkeypatch: pytest.MonkeyPatch, key: str, value: object
) -> None:
    document = json.loads(_single(FIXTURE).to_json({}))
    second = dict(document["items"][0], path=str(FIXTURE.with_name("other.csv")))
    second[key] = value
    document["items"].append(second)
    monkeypatch.setattr(box, "_safe_read", lambda *_: pytest.fail("Read before full validation"))
    with pytest.raises(ValueError):
        BoxProject.from_json(json.dumps(document))


def test_duplicate_sources_and_unsupported_projects_are_rejected() -> None:
    document = json.loads(_single(FIXTURE).to_json({}))
    document["items"].append(dict(document["items"][0], path=str(FIXTURE).upper()))
    with pytest.raises(ValueError, match="Duplicate"):
        BoxProject.from_json(json.dumps(document))
    for text in ("not JSON", "{}", "null", "[]", '{"version": 9}'):
        with pytest.raises(ValueError):
            BoxProject.from_json(text)
