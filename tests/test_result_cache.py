from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.measurement_profile import ANALYSIS_ALGORITHM_VERSION
from jv_curve_analyzer.core.models import AnalysisStatus
from jv_curve_analyzer.services.result_cache import ResultCache


def test_cache_key_and_exact_record_reuse(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")
    record = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    cache = ResultCache()

    key = cache.put(record)

    assert key.resolved_path == path.resolve()
    assert key.file_size == path.stat().st_size
    assert key.modification_time_ns == path.stat().st_mtime_ns
    assert key.source_sha256 == record.source_sha256
    assert len(key.source_sha256) == 64
    assert key.pixel_area_cm2 == 0.049
    assert key.algorithm_version == ANALYSIS_ALGORITHM_VERSION
    assert cache.get(path, pixel_area_cm2=0.049) is record


def test_cache_invalidates_changed_and_area_different_entries(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")
    cache = ResultCache()
    first = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    cache.put(first)
    cache.put_raw(first)

    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    assert cache.get(path, pixel_area_cm2=0.049) is None
    assert cache.get_raw(path) is None
    assert len(cache) == 0

    changed = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    cache.put(changed)
    cache.put_raw(changed)
    assert cache.get(path, pixel_area_cm2=0.05) is None
    assert len(cache) == 0
    assert cache.get_raw(path) is not None


def test_cache_retries_unparsed_invalid_but_accepts_parsed_qc_invalid(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")
    base = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    cache = ResultCache()
    unparsed = replace(
        base,
        status=AnalysisStatus.INVALID,
        curve=None,
        metrics=None,
        qc_report=None,
        errors=("Temporary parser failure",),
    )

    assert cache.put(unparsed) is None
    assert cache.get(path, pixel_area_cm2=0.049) is None

    parsed_invalid = replace(
        base,
        status=AnalysisStatus.INVALID,
        errors=("Deterministic QC failure",),
    )
    assert cache.put(parsed_invalid) is not None
    assert cache.get(path, pixel_area_cm2=0.049) is parsed_invalid


def test_cache_invalidates_missing_sources(tmp_path: Path) -> None:
    first = _write_curve(tmp_path / "first.csv")
    second = _write_curve(tmp_path / "second.csv")
    cache = ResultCache()
    cache.put(analyze_file(first, pixel_area_cm2=0.049, root_folder=tmp_path))
    cache.put(analyze_file(second, pixel_area_cm2=0.049, root_folder=tmp_path))

    first.unlink()

    assert cache.invalidate_missing() == 1
    assert cache.get(first, pixel_area_cm2=0.049) is None
    assert cache.get(second, pixel_area_cm2=0.049) is not None


def test_cache_detects_same_size_rewrite_with_restored_timestamp(tmp_path: Path) -> None:
    path = _write_curve(tmp_path / "curve.csv")
    original_stat = path.stat()
    original = path.read_text(encoding="utf-8")
    changed = (
        original.replace("0.001", "0.002", 1)
        .replace("0.0009", "0.0019", 1)
        .replace("0.0006", "0.0016", 1)
    )
    cache = ResultCache()
    record = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
    cache.put(record)
    cache.put_raw(record)

    path.write_text(changed, encoding="utf-8")
    os.utime(
        path,
        ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns),
    )
    assert path.stat().st_size == original_stat.st_size
    assert path.stat().st_mtime_ns == original_stat.st_mtime_ns

    assert cache.get(path, pixel_area_cm2=0.049) is None
    assert cache.get_raw(path) is None


def test_cache_capacity_evicts_oldest_complete_and_raw_entries(tmp_path: Path) -> None:
    paths = tuple(_write_curve(tmp_path / f"curve-{index}.csv") for index in range(3))
    cache = ResultCache(max_entries=2)

    for path in paths:
        record = analyze_file(path, pixel_area_cm2=0.049, root_folder=tmp_path)
        cache.put(record)
        cache.put_raw(record)

    assert cache.max_entries == 2
    assert len(cache) == 2
    assert {key.resolved_path for key in cache.keys()} == {
        paths[1].resolve(),
        paths[2].resolve(),
    }
    assert {key.resolved_path for key in cache.raw_keys()} == {
        paths[1].resolve(),
        paths[2].resolve(),
    }
    assert cache.get(paths[0], pixel_area_cm2=0.049) is None


@pytest.mark.parametrize("capacity", [0, -1, True, 1.5])
def test_cache_rejects_invalid_capacity(capacity: object) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        ResultCache(max_entries=capacity)  # type: ignore[arg-type]


def _write_curve(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n",
        encoding="utf-8",
    )
    return path
