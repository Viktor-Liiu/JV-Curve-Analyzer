"""Off-screen PNG/SVG and clipboard export regression tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from matplotlib.text import Text
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication, QImage

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.plot_options import PlotOptions
from jv_curve_analyzer.services.plot_export import (
    PlotExportFormat,
    PlotExportRequest,
    build_plot_mime_data,
    copy_plot_to_clipboard,
    export_plot_request,
    prepare_plot_export_target,
    render_export_figure,
    render_png_bytes,
    render_svg_bytes,
)
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_offscreen_png_is_opaque_by_default_and_can_be_transparent() -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    opaque = render_png_bytes(PlotExportRequest.single(record))
    transparent = render_png_bytes(
        PlotExportRequest.single(
            record,
            options=replace(PlotOptions(), transparent_background=True),
        )
    )

    opaque_image = QImage.fromData(opaque)
    transparent_image = QImage.fromData(transparent)
    assert opaque.startswith(b"\x89PNG\r\n\x1a\n")
    assert not opaque_image.isNull()
    assert not transparent_image.isNull()
    assert opaque_image.pixelColor(0, 0).alpha() == 255
    assert transparent_image.pixelColor(0, 0).alpha() == 0


def test_export_request_normalizes_a_caller_owned_sequence() -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    caller_records = [record]

    request = PlotExportRequest(caller_records)  # type: ignore[arg-type]
    caller_records.clear()

    assert request.records == (record,)


def test_offscreen_svg_is_vector_and_transparency_removes_canvas_fill() -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    opaque_svg = render_svg_bytes(PlotExportRequest.single(record)).decode("utf-8")
    transparent_svg = render_svg_bytes(
        PlotExportRequest.single(record).with_transparency(True)
    ).decode("utf-8")

    assert "<svg" in opaque_svg
    assert 'id="jv-curve"' in opaque_svg
    assert "<image" not in opaque_svg
    assert "fill: #ffffff" in _first_svg_patch(opaque_svg)
    assert "fill: none" in _first_svg_patch(transparent_svg)


def test_export_respects_options_and_does_not_mutate_live_preview(qtbot) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    assert widget.set_record(record)
    live_size = tuple(float(value) for value in widget.figure.get_size_inches())
    live_axes = tuple(widget.figure.axes)
    live_options = widget.options

    options = PlotOptions(
        show_voc_marker=False,
        show_jsc_marker=False,
        show_mpp_marker=False,
        show_pmax_area=False,
        show_ideal_rectangle=False,
        show_legend=False,
        show_grid=False,
        show_metrics_box=False,
    )
    export_figure = render_export_figure(PlotExportRequest.single(record, options=options))
    try:
        gids = {
            artist.get_gid()
            for axes in export_figure.axes
            for artist in axes.get_children()
            if artist.get_gid()
        }
        assert "voc-marker" not in gids
        assert "jsc-marker" not in gids
        assert "mpp-marker" not in gids
        assert "pmax-rectangle" not in gids
        assert "ideal-rectangle" not in gids
        assert "plot-information-box" not in gids
        assert export_figure.axes[0].get_legend() is None
    finally:
        export_figure.clear()

    assert tuple(float(value) for value in widget.figure.get_size_inches()) == live_size
    assert tuple(widget.figure.axes) == live_axes
    assert widget.options is live_options


def test_preview_and_export_share_one_lower_left_information_box(qtbot) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    assert widget.set_record(record)

    export_figure = render_export_figure(PlotExportRequest.single(record))
    try:
        boxes = [
            artist
            for artist in export_figure.axes[0].get_children()
            if artist.get_gid() == "plot-information-box"
        ]
        assert len(boxes) == 1
        export_box = boxes[0]
        assert export_box.loc == 3
        assert export_figure.axes[0].get_legend() is None
        export_text = {
            text.get_text() for text in export_box.findobj(Text) if text.get_text().strip()
        }
        assert set(widget.information_legend_labels) <= export_text
        assert set(widget.information_metric_lines) <= export_text
    finally:
        export_figure.clear()


def test_normal_overlay_export_has_legend_but_simplified_export_does_not(
    tmp_path: Path,
) -> None:
    first = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            first,
            absolute_path=tmp_path / f"Pixel {index}.csv",
            relative_path=Path(f"Pixel {index}.csv"),
            display_name=f"Pixel {index}.csv",
        )
        for index in range(1, 52)
    )
    normal = render_export_figure(PlotExportRequest.overlay(records[:5], mode=OverlayMode.NORMAL))
    simplified = render_export_figure(
        PlotExportRequest.overlay(
            records,
            mode=OverlayMode.SIMPLIFIED,
            selected_count=75,
        )
    )
    try:
        assert normal.axes[0].get_legend() is not None
        assert len(normal.axes[0].lines) >= 5
        assert simplified.axes[0].get_legend() is None
        assert "simplified" in simplified.axes[0].get_title().casefold()
        assert "51 curves" in simplified.texts[0].get_text()
        assert "75 selected" in simplified.texts[0].get_text()
    finally:
        normal.clear()
        simplified.clear()


def test_clipboard_mime_data_and_atomic_request_export(tmp_path: Path) -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    request = PlotExportRequest.single(record)
    png_mime = build_plot_mime_data(request, PlotExportFormat.PNG)
    svg_mime = build_plot_mime_data(request, PlotExportFormat.SVG)

    assert png_mime.hasFormat("image/png")
    assert png_mime.hasImage()
    assert bytes(png_mime.data("image/png")).startswith(b"\x89PNG\r\n\x1a\n")
    assert svg_mime.hasFormat("image/svg+xml")
    assert svg_mime.hasText()
    assert "<svg" in svg_mime.text()

    prepared = prepare_plot_export_target(tmp_path / "clean-export.svg")
    assert export_plot_request(request, prepared) == prepared.target
    assert "<svg" in prepared.target.read_text(encoding="utf-8")


@pytest.mark.parametrize("image_format", tuple(PlotExportFormat))
def test_copy_plot_publishes_requested_native_mime_to_real_qt_clipboard(
    qapp,  # type: ignore[no-untyped-def]
    image_format: PlotExportFormat,
) -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    request = PlotExportRequest.single(record)
    clipboard = QGuiApplication.clipboard()
    assert clipboard is not None
    clipboard.clear()

    copy_plot_to_clipboard(request, image_format, clipboard=clipboard)

    published = clipboard.mimeData()
    assert published is not None
    expected_mime = "image/png" if image_format is PlotExportFormat.PNG else "image/svg+xml"
    assert published.hasFormat(expected_mime)
    assert bytes(published.data(expected_mime))
    clipboard.clear()


def test_copy_plot_rejects_an_unavailable_clipboard(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    request = PlotExportRequest.single(record)
    monkeypatch.setattr(
        "jv_curve_analyzer.services.plot_export.QGuiApplication.clipboard",
        lambda: None,
    )

    with pytest.raises(RuntimeError, match="not available"):
        copy_plot_to_clipboard(request, PlotExportFormat.PNG)


@pytest.mark.parametrize("image_format", tuple(PlotExportFormat))
def test_copy_plot_propagates_clipboard_write_failure(
    image_format: PlotExportFormat,
) -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)

    class FailingClipboard:
        def setMimeData(self, _mime_data: QMimeData) -> None:  # noqa: N802 - Qt API spelling
            raise RuntimeError("clipboard backend failed")

    with pytest.raises(RuntimeError, match="backend failed"):
        copy_plot_to_clipboard(
            PlotExportRequest.single(record),
            image_format,
            clipboard=FailingClipboard(),  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("image_format", tuple(PlotExportFormat))
def test_copy_plot_detects_silent_clipboard_rejection(
    image_format: PlotExportFormat,
) -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)

    class RejectingClipboard:
        def setMimeData(self, _mime_data: QMimeData) -> None:  # noqa: N802 - Qt API spelling
            return

        def mimeData(self) -> QMimeData:  # noqa: N802 - Qt API spelling
            return QMimeData()

    with pytest.raises(RuntimeError, match="did not accept"):
        copy_plot_to_clipboard(
            PlotExportRequest.single(record),
            image_format,
            clipboard=RejectingClipboard(),  # type: ignore[arg-type]
        )


def _first_svg_patch(svg: str) -> str:
    start = svg.index('id="patch_1"')
    end = svg.index("</g>", start)
    return svg[start:end]
