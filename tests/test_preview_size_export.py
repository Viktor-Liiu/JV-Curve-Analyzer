"""The copy and save paths preserve the canvas shown at the time of the click."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree

import pytest
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PySide6.QtGui import QImage

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.plotting.plot_options import PlotOptions
from jv_curve_analyzer.services.plot_export import (
    PNG_EXPORT_DPI,
    PlotExportFormat,
    PlotExportRequest,
    build_plot_mime_data,
    capture_png_raster,
    encode_png,
    export_plot_request,
    prepare_plot_export_target,
    render_export_figure,
)
from jv_curve_analyzer.ui.detail_panel import DetailPanel
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


@pytest.mark.parametrize("count", [1, 3, 51])
def test_resize_preserves_plot_geometry_for_copy_and_save(
    qtbot, tmp_path: Path, count: int
) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            reference,
            absolute_path=tmp_path / f"Pixel {index}.csv",
            relative_path=Path(f"Pixel {index}.csv"),
            display_name=f"Pixel {index}.csv",
        )
        for index in range(count)
    )
    panel = DetailPanel(options=PlotOptions(transparent_background=count == 3))
    qtbot.addWidget(panel)
    panel.resize(600, 760)
    panel.show_records(records)
    panel.show()
    widget = panel.plot_widget if count == 1 else panel.overlay_plot_widget
    qtbot.waitUntil(
        lambda: widget.canvas.isVisible() and not widget.canvas.resize_draw_timer.isActive()
    )
    old_size = tuple(widget.figure.get_size_inches())
    small = panel.current_export_request
    assert small is not None and small.preview_size_inches == pytest.approx(old_size)

    panel.resize(1040, 935)
    qtbot.waitUntil(lambda: widget.figure.get_figwidth() > old_size[0])
    # Snapshot synchronously, even if the debounced on-screen draw hasn't fired.
    large = panel.current_export_request
    assert large is not None and large.preview_size_inches is not None
    assert large.preview_size_inches[1] > old_size[1]
    assert small.preview_size_inches == pytest.approx(old_size)
    assert large.preview_size_inches == pytest.approx(
        (
            widget.canvas.width() * widget.canvas.device_pixel_ratio / widget.figure.dpi,
            widget.canvas.height() * widget.canvas.device_pixel_ratio / widget.figure.dpi,
        )
    )
    assert large.preview_size_inches[0] / large.preview_size_inches[1] != pytest.approx(
        old_size[0] / old_size[1]
    )
    live_axes = widget.axes
    rendered = render_export_figure(large)
    try:
        assert rendered.axes[0].get_position().bounds == pytest.approx(
            live_axes.get_position().bounds
        )
        assert rendered.axes[0].get_legend() is None
        assert not rendered.texts  # no extra overlay footer
        assert rendered.axes[0].get_title() == live_axes.get_title()
        assert len(rendered.axes[0].lines) == len(live_axes.lines)
    finally:
        rendered.clear()

    # A user's local matplotlibrc must not override the full plot bounds.
    with rc_context({"savefig.bbox": "tight"}):
        for index, request in enumerate((small, large)):
            assert request.preview_size_inches is not None
            width, height = request.preview_size_inches
            for fmt in PlotExportFormat:
                mime = build_plot_mime_data(request, fmt)
                target = prepare_plot_export_target(tmp_path / f"plot-{index}{fmt.suffix}")
                saved = export_plot_request(request, target).read_bytes()
                if fmt is PlotExportFormat.PNG:
                    encoded = encode_png(capture_png_raster(request))
                    optimized = build_plot_mime_data(request, fmt, png=encoded)
                    clipboard_image = optimized.imageData()
                    expected = QImage.fromData(saved).convertToFormat(QImage.Format.Format_RGBA8888)
                    png_image = QImage.fromData(bytes(optimized.data("image/png")))
                    assert png_image.convertToFormat(QImage.Format.Format_RGBA8888) == expected
                    assert clipboard_image == expected
                    assert png_image.dotsPerMeterX() == round(PNG_EXPORT_DPI / 0.0254)
                    assert clipboard_image.dotsPerMeterY() == png_image.dotsPerMeterY()
                    for payload in (saved, bytes(mime.data("image/png"))):
                        image = QImage.fromData(payload)
                        assert not image.isNull()
                        assert image.width() == pytest.approx(width * PNG_EXPORT_DPI, abs=1)
                        assert image.height() == pytest.approx(height * PNG_EXPORT_DPI, abs=1)
                        assert image.pixelColor(0, 0).alpha() == (0 if count == 3 else 255)
                    assert mime.imageData().size() == image.size()
                else:
                    for payload in (saved, bytes(mime.data("image/svg+xml"))):
                        svg = ElementTree.fromstring(payload)
                        view_box = [float(v) for v in svg.attrib["viewBox"].split()]
                        assert view_box == pytest.approx([0, 0, width * 72, height * 72])
                        assert b"<image" not in payload
                        assert b"overlay-export-summary" not in payload
                        assert b"overlay-legend" not in payload
                        if count == 1:
                            assert b' id="jv-curve"' in payload
                            assert b"PCE = 20.22%" in payload
                        else:
                            assert payload.count(b'id="overlay-curve-') == count
    assert widget.axes is live_axes
    assert tuple(widget.figure.get_size_inches()) == pytest.approx(large.preview_size_inches)


@pytest.mark.parametrize("bad_value", [0.0, -1.0, float("nan"), float("inf")])
def test_reject_unusable_preview_dimensions(bad_value: float) -> None:
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    with pytest.raises(ValueError, match="Preview dimensions"):
        PlotExportRequest.single(record, preview_size_inches=(bad_value, 4.0))


def test_compact_preview_moves_information_off_the_curve_and_restores_it(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    widget.setMinimumHeight(120)
    widget.show()
    widget.set_record(record)
    axes = widget.axes
    box = widget.information_box
    for width, height, compact in ((460, 260, True), (460, 170, True), (900, 700, False)):
        widget.resize(width, height)
        qtbot.waitUntil(lambda: not widget.canvas.resize_draw_timer.isActive())
        widget.canvas.draw()
        assert widget.axes is axes and widget.information_box is box
        bounds = box.get_window_extent(widget.canvas.get_renderer())
        assert bounds.overlaps(axes.bbox) != compact
        assert 0 <= bounds.x0 < bounds.x1 <= widget.figure.bbox.width
        assert 0 <= bounds.y0 < bounds.y1 <= widget.figure.bbox.height
        request = PlotExportRequest.single(
            record, preview_size_inches=tuple(widget.figure.get_size_inches())
        )
        exported = render_export_figure(request)
        try:
            exported.set_dpi(PNG_EXPORT_DPI)
            canvas = FigureCanvasAgg(exported)
            canvas.draw()
            saved_axes = exported.axes[0]
            saved_box = next(
                item for item in saved_axes.artists if item.get_gid() == "plot-information-box"
            )
            saved_bounds = saved_box.get_window_extent(canvas.get_renderer())
            assert saved_bounds.overlaps(saved_axes.bbox) != compact
            assert saved_axes.get_position().bounds == pytest.approx(axes.get_position().bounds)
            assert saved_axes.yaxis.label.get_fontsize() == axes.yaxis.label.get_fontsize()
            assert all(
                not text.get_window_extent(canvas.get_renderer()).overlaps(saved_bounds)
                for text in saved_axes.texts
            )
        finally:
            exported.clear()
