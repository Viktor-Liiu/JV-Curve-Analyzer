from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from jv_curve_analyzer.services.folder_scanner import (
    ANALYSIS_EXPORT_CSV_HEADERS,
    FolderScanError,
    discover_csv_files,
    is_analysis_export_csv,
    scan_folder,
)


def test_direct_discovery_is_case_insensitive_and_excludes_outputs(tmp_path: Path) -> None:
    valid = _write(tmp_path / "Pixel 2.CSV", "V (V),I (A)\n0,0\n")
    _write(tmp_path / "notes.txt", "not a curve")
    _write(tmp_path / "jv_analysis_results.csv", "export")
    _write(tmp_path / "JV_ANALYSIS_RESULTS_2026-07-19.CSV", "export")
    _write(tmp_path / "nested" / "Pixel 1.csv", "V (V),I (A)\n0,0\n")
    before = (valid.read_bytes(), valid.stat().st_mtime_ns)

    discovered = discover_csv_files(tmp_path)

    assert discovered == [valid.resolve()]
    assert (valid.read_bytes(), valid.stat().st_mtime_ns) == before


def test_export_detection_requires_full_header_and_prefers_measurement_schema(
    tmp_path: Path,
) -> None:
    complete_export = _write(
        tmp_path / "renamed-export.csv",
        ",".join(ANALYSIS_EXPORT_CSV_HEADERS) + "\n",
    )
    partial_signature = _write(
        tmp_path / "partial.csv",
        "File Name,Relative Path,Voc (V)\nvalue,value,1\n",
    )
    measurement_header = (*ANALYSIS_EXPORT_CSV_HEADERS, "V (V)", "I (A)")
    measurement = _write(
        tmp_path / "measurement.csv",
        ",".join(measurement_header) + "\n" + ",".join([""] * 14 + ["0", "0.001"]) + "\n",
    )

    discovered = discover_csv_files(tmp_path)

    assert complete_export not in discovered
    assert set(discovered) == {measurement.resolve(), partial_signature.resolve()}
    assert is_analysis_export_csv(complete_export)
    assert not is_analysis_export_csv(partial_signature)
    assert not is_analysis_export_csv(measurement)


def test_recursive_discovery_uses_natural_relative_path_order(tmp_path: Path) -> None:
    expected = [
        _write(tmp_path / "Sample 2" / "Pixel 2.csv", "curve"),
        _write(tmp_path / "Sample 2" / "Pixel 10.csv", "curve"),
        _write(tmp_path / "Sample 10" / "Pixel 1.csv", "curve"),
    ]
    _write(tmp_path / "Sample 1" / "jv_analysis_results_copy.csv", "export")

    discovered = discover_csv_files(tmp_path, include_subfolders=True)

    assert discovered == [path.resolve() for path in expected]


@pytest.mark.skipif(os.name != "nt", reason="Windows junction behavior")
def test_recursive_discovery_does_not_follow_junction_cycle(tmp_path: Path) -> None:
    source = _write(tmp_path / "nested" / "curve.csv", "V (V),I (A)\n0,0\n")
    junction = tmp_path / "nested" / "loop"
    created = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(tmp_path)],
        capture_output=True,
        check=False,
        text=True,
    )
    if created.returncode != 0:
        if os.getenv("CI"):
            pytest.fail(f"Cannot run real junction loop regression: {created.stderr.strip()}")
        pytest.skip(f"Could not create test junction: {created.stderr.strip()}")

    try:
        discovered = discover_csv_files(tmp_path, include_subfolders=True)
    finally:
        os.rmdir(junction)

    assert discovered == [source.resolve()]


def test_recursive_discovery_handles_one_thousand_files_without_duplicates(
    tmp_path: Path,
) -> None:
    expected = {
        _write(
            tmp_path / f"batch-{index // 100:02d}" / f"curve-{index:04d}.csv",
            "V (V),I (A)\n0,0\n",
        ).resolve()
        for index in range(1000)
    }

    discovered = discover_csv_files(tmp_path, include_subfolders=True)

    assert len(discovered) == 1000
    assert set(discovered) == expected


def test_recursive_discovery_honors_cancellation_between_candidates(tmp_path: Path) -> None:
    for index in range(100):
        _write(tmp_path / "nested" / f"curve-{index:03d}.csv", "V (V),I (A)\n0,0\n")
    checks = 0

    def cancel_during_discovery() -> None:
        nonlocal checks
        checks += 1
        if checks == 12:
            raise _DiscoveryCancelled

    with pytest.raises(_DiscoveryCancelled):
        discover_csv_files(
            tmp_path,
            include_subfolders=True,
            cancellation_check=cancel_during_discovery,
        )

    assert checks == 12


def test_scan_folder_returns_absolute_relative_and_display_paths(tmp_path: Path) -> None:
    source = _write(tmp_path / "Run 2" / "Pixel 3.csv", "curve")

    rows = scan_folder(tmp_path, include_subfolders=True)

    assert len(rows) == 1
    assert rows[0].absolute_path == source.resolve()
    assert rows[0].relative_path == Path("Run 2") / "Pixel 3.csv"
    assert rows[0].display_name == "Pixel 3.csv"


def test_missing_folder_and_file_path_are_structured_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    with pytest.raises(FolderScanError) as missing_error:
        discover_csv_files(missing)
    assert missing_error.value.code == "folder_not_found"
    assert missing_error.value.path == missing

    file_path = _write(tmp_path / "file.csv", "curve")
    with pytest.raises(FolderScanError) as file_error:
        discover_csv_files(file_path)
    assert file_error.value.code == "not_a_directory"


def test_directory_read_error_is_structured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def deny_read(_path: Path):  # type: ignore[no-untyped-def]
        raise PermissionError("access denied")

    monkeypatch.setattr(Path, "iterdir", deny_read)

    with pytest.raises(FolderScanError) as raised:
        discover_csv_files(tmp_path)

    assert raised.value.code == "directory_read_error"
    assert raised.value.path == tmp_path.resolve()


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


class _DiscoveryCancelled(Exception):
    pass


@pytest.mark.skipif(os.name != "nt", reason="Windows junction behavior")
def test_real_junction_pruned_before_descent(monkeypatch: pytest.MonkeyPatch) -> None:
    from jv_curve_analyzer.services.folder_scanner import _recursive_candidates

    drive = Path(os.environ["SystemRoot"]).anchor
    link = Path(drive) / "Documents and Settings"
    if not link.is_junction():
        pytest.skip("This Windows image omits its compatibility junction")
    # A synthetic top-down walk supplies only the known junction. No system files are read.
    directories = [link.name]
    monkeypatch.setattr(os, "walk", lambda *a, **kw: iter([(drive, directories, [])]))
    assert _recursive_candidates(Path(drive), cancellation_check=None) == []
    assert directories == []
