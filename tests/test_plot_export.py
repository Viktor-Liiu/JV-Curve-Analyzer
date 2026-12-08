"""Phase 7 tests for reusable PNG/SVG current-plot export."""

from __future__ import annotations

import os
import struct
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog, QWidget

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.services.plot_export import (
    PNG_EXPORT_DPI,
    PNG_FILE_FILTER,
    SVG_FILE_FILTER,
    PlotExportCancelled,
    PlotExportFormat,
    PlotExportTargetChangedError,
    export_current_plot,
    plot_export_format_from_filter,
    prepare_plot_export_target,
    publish_plot_bytes,
    snapshot_plot_export_target,
)
from jv_curve_analyzer.ui.dialogs.plot_export_dialog import choose_plot_export_target
from jv_curve_analyzer.ui.overlay_plot import OverlayPlotWidget
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_prepare_target_normalizes_extension_without_filesystem_probes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_probe(*_args: object, **_kwargs: object) -> bool:
        raise AssertionError("target preparation must not query the filesystem")

    monkeypatch.setattr(Path, "exists", unexpected_probe)
    monkeypatch.setattr(Path, "is_dir", unexpected_probe)
    monkeypatch.setattr(Path, "is_file", unexpected_probe)
    monkeypatch.setattr(Path, "is_symlink", unexpected_probe)

    default_target = prepare_plot_export_target(tmp_path / "current-plot")
    assert default_target.target == tmp_path / "current-plot.png"
    assert default_target.image_format is PlotExportFormat.PNG

    inferred_svg = prepare_plot_export_target(tmp_path / "curve.SVG")
    assert inferred_svg.target == tmp_path / "curve.svg"
    assert inferred_svg.image_format is PlotExportFormat.SVG

    filter_wins = prepare_plot_export_target(
        tmp_path / "curve.svg",
        selected_filter=PNG_FILE_FILTER,
    )
    assert filter_wins.target == tmp_path / "curve.png"
    assert filter_wins.image_format is PlotExportFormat.PNG

    selected_svg = prepare_plot_export_target(
        tmp_path / "curve.unsupported",
        selected_filter=SVG_FILE_FILTER,
    )
    assert selected_svg.target == tmp_path / "curve.svg"

    with pytest.raises(ValueError, match="Unsupported plot export extension"):
        prepare_plot_export_target(tmp_path / "curve.pdf")
    with pytest.raises(ValueError, match="Unsupported plot export filter"):
        plot_export_format_from_filter("PDF files (*.pdf)")


def test_publish_validates_missing_parent_and_directory_target(tmp_path: Path) -> None:
    missing = prepare_plot_export_target(tmp_path / "missing" / "curve.png")
    with pytest.raises(FileNotFoundError, match="does not exist"):
        publish_plot_bytes(b"rendered", missing)

    directory_target = tmp_path / "curve.png"
    directory_target.mkdir()
    prepared_directory = prepare_plot_export_target(directory_target)
    with pytest.raises(IsADirectoryError, match="target is a directory"):
        publish_plot_bytes(b"rendered", prepared_directory)


def test_confirmed_overwrite_rejects_same_size_content_change_with_restored_mtime(
    tmp_path: Path,
) -> None:
    target = tmp_path / "confirmed.svg"
    original_payload = b"A" * 64
    replacement_payload = b"B" * 64
    target.write_bytes(original_payload)
    prepared = prepare_plot_export_target(target)
    confirmed_snapshot = snapshot_plot_export_target(target)
    original_stat = target.stat()

    target.write_bytes(replacement_payload)
    os.utime(
        target,
        ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns),
    )
    replacement_snapshot = snapshot_plot_export_target(target)
    assert replacement_snapshot.size == confirmed_snapshot.size
    assert replacement_snapshot.modified_ns == confirmed_snapshot.modified_ns
    assert replacement_snapshot.sha256 != confirmed_snapshot.sha256

    # Match every current metadata field while retaining the hash of the file
    # that the user confirmed. Only content fingerprinting can reject this.
    metadata_only_match = replace(
        replacement_snapshot,
        sha256=confirmed_snapshot.sha256,
    )

    with pytest.raises(PlotExportTargetChangedError, match="changed"):
        publish_plot_bytes(
            b"new rendered plot",
            prepared,
            overwrite=True,
            expected_target=metadata_only_match,
        )
    assert target.read_bytes() == replacement_payload


def test_cancelled_publish_cleans_temporary_file_without_committing(tmp_path: Path) -> None:
    target = tmp_path / "cancelled.png"
    prepared = prepare_plot_export_target(target)
    checks = 0

    def cancel_after_write() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 4

    with pytest.raises(PlotExportCancelled, match="cancelled"):
        publish_plot_bytes(
            b"complete rendered payload",
            prepared,
            cancel_requested=cancel_after_write,
        )

    assert not target.exists()
    assert not tuple(tmp_path.glob(".cancelled-*"))


def test_atomic_no_clobber_failure_never_exposes_partial_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "atomic.png"
    prepared = prepare_plot_export_target(target)

    def fail_atomic_publish(*_args: object, **_kwargs: object) -> None:
        raise OSError("atomic publication unavailable")

    operation = "rename" if os.name == "nt" else "link"
    monkeypatch.setattr(os, operation, fail_atomic_publish)

    with pytest.raises(OSError, match="atomic publication unavailable"):
        publish_plot_bytes(b"complete rendered payload", prepared)

    assert not target.exists()
    assert not tuple(tmp_path.glob(".atomic-*"))


def test_existing_target_is_prepared_but_not_overwritten_without_confirmation(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    target = tmp_path / "curve.png"
    target.write_bytes(b"keep me")
    prepared = prepare_plot_export_target(target)
    assert prepared.requires_overwrite_confirmation

    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    assert widget.set_record(analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049))

    with pytest.raises(FileExistsError, match="already exists"):
        export_current_plot(widget, prepared)
    assert target.read_bytes() == b"keep me"

    exported = export_current_plot(widget, prepared, overwrite=True)
    assert exported == target
    assert target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_current_single_plot_exports_300_dpi_png(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    prepared = prepare_plot_export_target(tmp_path / "reference", selected_filter=PNG_FILE_FILTER)

    with pytest.raises(RuntimeError, match="No currently displayed plot"):
        export_current_plot(widget, prepared)

    assert widget.set_record(analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049))
    exported = export_current_plot(widget, prepared)

    assert exported == tmp_path / "reference.png"
    assert exported.stat().st_size > 10_000
    assert exported.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert _png_dpi(exported) == pytest.approx(PNG_EXPORT_DPI, abs=0.1)


def test_current_overlay_exports_vector_svg(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    second = replace(
        reference,
        absolute_path=tmp_path / "Pixel 2.csv",
        relative_path=Path("Pixel 2.csv"),
        display_name="Pixel 2.csv",
    )
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    widget.set_records((reference, second))
    prepared = prepare_plot_export_target(tmp_path / "overlay.PNG", selected_filter=SVG_FILE_FILTER)

    exported = export_current_plot(widget, prepared)
    svg = exported.read_text(encoding="utf-8")

    assert exported == tmp_path / "overlay.svg"
    assert exported.stat().st_size > 10_000
    assert "<svg" in svg
    assert 'id="overlay-curve-0"' in svg
    assert "<image" not in svg


def test_save_dialog_returns_normalized_target_or_none(
    qtbot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    parent = QWidget()
    qtbot.addWidget(parent)
    calls: list[tuple[str, str, str]] = []

    def choose_svg(
        _parent: QWidget,
        title: str,
        suggested: str,
        filters: str,
        selected_filter: str,
        options: QFileDialog.Option,
    ) -> tuple[str, str]:
        calls.append((title, suggested, filters))
        assert selected_filter == PNG_FILE_FILTER
        assert options == QFileDialog.Option.DontConfirmOverwrite
        return (str(tmp_path / "chosen.png"), SVG_FILE_FILTER)

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_svg)
    chosen = choose_plot_export_target(parent, tmp_path / "suggested")

    assert chosen is not None
    assert chosen.target == tmp_path / "chosen.svg"
    assert chosen.image_format is PlotExportFormat.SVG
    assert calls[0][0] == "Export Current Plot"
    assert calls[0][1].endswith("suggested.png")
    assert PNG_FILE_FILTER in calls[0][2] and SVG_FILE_FILTER in calls[0][2]

    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args: ("", PNG_FILE_FILTER),
    )
    assert choose_plot_export_target(parent, tmp_path / "suggested") is None


def test_explicit_save_dialog_restricts_the_requested_format(
    qtbot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    parent = QWidget()
    qtbot.addWidget(parent)
    captured: list[tuple[str, str, str]] = []

    def choose_png(
        _parent: QWidget,
        title: str,
        suggested: str,
        filters: str,
        selected_filter: str,
        _options: QFileDialog.Option,
    ) -> tuple[str, str]:
        captured.append((title, filters, selected_filter))
        assert suggested.endswith("explicit.png")
        return (str(tmp_path / "saved"), selected_filter)

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_png)

    chosen = choose_plot_export_target(
        parent,
        tmp_path / "explicit.svg",
        default_format=PlotExportFormat.PNG,
        title="Save PNG Plot",
        fixed_format=True,
    )

    assert chosen is not None
    assert chosen.target == tmp_path / "saved.png"
    assert chosen.image_format is PlotExportFormat.PNG
    assert captured == [("Save PNG Plot", PNG_FILE_FILTER, PNG_FILE_FILTER)]


def _png_dpi(path: Path) -> float:
    """Read the PNG pHYs pixels-per-metre value emitted by Matplotlib."""
    payload = path.read_bytes()
    offset = 8
    while offset < len(payload):
        length = struct.unpack(">I", payload[offset : offset + 4])[0]
        chunk_type = payload[offset + 4 : offset + 8]
        data = payload[offset + 8 : offset + 8 + length]
        if chunk_type == b"pHYs":
            pixels_per_metre_x, _pixels_per_metre_y, unit = struct.unpack(">IIB", data)
            assert unit == 1
            return pixels_per_metre_x * 0.0254
        offset += 12 + length
    raise AssertionError("PNG did not contain a physical-resolution chunk")
