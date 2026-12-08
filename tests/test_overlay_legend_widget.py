"""Focused tests for the bounded interactive overlay legend."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.formatting import MISSING_VALUE
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.overlay_legend_model import (
    COLOR_ROLE,
    ENTRY_ROLE,
    OverlayLegendColumn,
    OverlayLegendEntry,
    OverlayLegendTableModel,
)
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS
from jv_curve_analyzer.ui.overlay_plot import (
    OVERLAY_LEGEND_MAXIMUM_WIDTH,
    OVERLAY_LEGEND_MINIMUM_WIDTH,
    OverlayPlotWidget,
)

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_legend_model_preserves_exact_order_color_name_and_pce() -> None:
    entries = (
        OverlayLegendEntry("#1a2b3c", "Batch A\\Pixel.csv", 20.224),
        OverlayLegendEntry("#abcdef", "Batch B\\Pixel.csv", None),
    )
    model = OverlayLegendTableModel(entries)

    assert model.entries == entries
    assert model.rowCount() == 2
    assert model.columnCount() == 3
    for row, entry in enumerate(entries):
        color_index = model.index(row, int(OverlayLegendColumn.COLOR))
        curve_index = model.index(row, int(OverlayLegendColumn.CURVE))
        pce_index = model.index(row, int(OverlayLegendColumn.PCE))
        assert model.data(color_index, COLOR_ROLE) == entry.color
        assert model.data(color_index, ENTRY_ROLE) is entry
        background = model.data(color_index, int(Qt.ItemDataRole.BackgroundRole))
        assert isinstance(background, QColor)
        assert background.name() == entry.color
        assert model.data(curve_index) == entry.display_name
        assert model.data(pce_index) == ("20.22%" if row == 0 else MISSING_VALUE)

    with pytest.raises(FrozenInstanceError):
        entries[0].color = "#000000"  # type: ignore[misc]
    with pytest.raises(ValueError, match="must be unique"):
        model.set_entries(
            (
                OverlayLegendEntry("#000000", "Pixel.csv", 1.0),
                OverlayLegendEntry("#ffffff", "PIXEL.CSV", 2.0),
            )
        )


def test_normal_legend_is_bounded_and_scrollable(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    widget.resize(700, 360)
    widget.show()

    widget.set_records(_records(reference, 50))
    qtbot.waitUntil(lambda: widget.legend_view.verticalScrollBar().maximum() > 0)

    assert widget.minimumWidth() == 460
    assert widget.minimumHeight() == 320
    assert widget.legend_view.minimumWidth() == OVERLAY_LEGEND_MINIMUM_WIDTH
    assert widget.legend_view.maximumWidth() == OVERLAY_LEGEND_MAXIMUM_WIDTH
    assert (
        OVERLAY_LEGEND_MINIMUM_WIDTH <= widget.legend_view.width() <= OVERLAY_LEGEND_MAXIMUM_WIDTH
    )
    assert widget.legend_view.verticalScrollMode() is QAbstractItemView.ScrollMode.ScrollPerPixel
    assert not widget.legend_view.isHidden()
    assert not widget.legend_toggle.isHidden()
    assert widget.legend_toggle.isChecked()
    widget.close()


def test_axes_geometry_is_stable_for_5_18_and_50_curves(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    positions: list[tuple[float, float, float, float]] = []

    for count in (5, 18, 50):
        widget.set_records(_records(reference, count))
        assert widget.axes is not None
        assert widget.axes.get_legend() is None
        assert widget.legend is None
        assert widget.figure.subplotpars.right == pytest.approx(0.97)
        positions.append(tuple(widget.axes.get_position().bounds))

    assert positions[1] == pytest.approx(positions[0], abs=1e-12)
    assert positions[2] == pytest.approx(positions[0], abs=1e-12)
    widget.close()


def test_simplified_legend_starts_collapsed_and_toggle_expands_it(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    widget.resize(760, 420)
    widget.show()

    summary = widget.set_records(_records(reference, 51))

    assert summary is not None
    assert summary.mode is OverlayMode.SIMPLIFIED
    assert widget.legend_model.rowCount() == 51
    assert widget.legend_view.isHidden()
    assert not widget.legend_toggle.isHidden()
    assert not widget.legend_toggle.isChecked()
    assert widget.legend_toggle.accessibleName() == "Toggle overlay curve legend"
    assert widget.legend_toggle.text() == "Show legend (51)"

    qtbot.mouseClick(widget.legend_toggle, Qt.MouseButton.LeftButton)
    assert not widget.legend_view.isHidden()
    assert widget.legend_toggle.isChecked()
    assert widget.legend_toggle.text() == "Hide legend"
    assert widget.axes is not None
    assert widget.axes.get_legend() is None
    widget.close()


def test_show_legend_option_hides_qt_legend_without_dropping_rows(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    widget.show()
    widget.set_records(_records(reference, 5))

    hidden_options = replace(DEFAULT_PLOT_OPTIONS, show_legend=False)
    widget.set_options(hidden_options)

    assert widget.legend_model.rowCount() == 5
    assert widget.legend_view.isHidden()
    assert widget.legend_toggle.isHidden()
    assert widget.axes is not None
    assert widget.axes.get_legend() is None

    widget.set_options(DEFAULT_PLOT_OPTIONS)
    assert not widget.legend_view.isHidden()
    assert not widget.legend_toggle.isHidden()
    assert widget.legend_toggle.isChecked()
    assert widget.axes is not None
    assert widget.axes.get_legend() is None
    widget.close()


def _records(reference: AnalysisRecord, count: int) -> tuple[AnalysisRecord, ...]:
    return tuple(
        replace(
            reference,
            absolute_path=Path(f"C:/data/Batch {index}/Pixel.csv"),
            relative_path=Path(f"Batch {index}/Pixel.csv"),
            display_name="Pixel.csv",
        )
        for index in range(1, count + 1)
    )
