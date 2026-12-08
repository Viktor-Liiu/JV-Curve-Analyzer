from __future__ import annotations

from dataclasses import fields, replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy

from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.ui.plot_controls import PlotControls


def test_defaults_match_immutable_plot_options(qtbot) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)

    assert controls.options == DEFAULT_PLOT_OPTIONS
    assert set(controls.option_checkboxes) == {field.name for field in fields(PlotOptions)}
    assert controls.options is not DEFAULT_PLOT_OPTIONS


@pytest.mark.parametrize("option_name", [field.name for field in fields(PlotOptions)])
def test_every_checkbox_maps_to_its_plot_option(
    qtbot, option_name: str
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)
    checkbox = controls.option_checkboxes[option_name]
    expected = replace(DEFAULT_PLOT_OPTIONS, **{option_name: not checkbox.isChecked()})
    spy = QSignalSpy(controls.options_changed)

    checkbox.setChecked(not checkbox.isChecked())

    assert controls.options == expected
    assert spy.count() == 1
    assert spy.at(0) == [expected]


def test_set_options_restores_all_values_without_emitting(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)
    restored = PlotOptions(
        show_voc_marker=False,
        show_jsc_marker=False,
        show_mpp_marker=False,
        show_pmax_area=False,
        show_ideal_rectangle=False,
        show_legend=False,
        show_grid=False,
        show_metrics_box=False,
        show_metric_voc=False,
        show_metric_jsc=False,
        show_metric_ff=False,
        show_metric_pce=False,
        transparent_background=True,
    )
    spy = QSignalSpy(controls.options_changed)

    controls.set_options(restored)

    assert controls.options == restored
    assert spy.count() == 0


def test_metrics_master_preserves_independent_choices(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)
    controls.metric_ff_checkbox.setChecked(False)

    controls.show_metrics_checkbox.setChecked(False)

    assert not controls.metric_voc_checkbox.isEnabled()
    assert not controls.metric_jsc_checkbox.isEnabled()
    assert not controls.metric_ff_checkbox.isEnabled()
    assert not controls.metric_pce_checkbox.isEnabled()
    assert controls.options.show_metric_voc
    assert controls.options.show_metric_jsc
    assert not controls.options.show_metric_ff
    assert controls.options.show_metric_pce

    controls.show_metrics_checkbox.setChecked(True)
    assert controls.metric_voc_checkbox.isEnabled()
    assert not controls.metric_ff_checkbox.isChecked()


def test_overlay_mode_hides_only_single_curve_controls_and_preserves_state(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)
    controls.show()
    original = controls.options

    controls.set_overlay_mode(True)

    assert controls.overlay_mode
    for option_name in (
        "show_voc_marker",
        "show_jsc_marker",
        "show_mpp_marker",
        "show_pmax_area",
        "show_ideal_rectangle",
        "show_metrics_box",
        "show_metric_voc",
        "show_metric_jsc",
        "show_metric_ff",
        "show_metric_pce",
    ):
        assert controls.option_checkboxes[option_name].isHidden()
    for option_name in ("show_legend", "show_grid", "transparent_background"):
        checkbox = controls.option_checkboxes[option_name]
        assert not checkbox.isHidden()
        assert checkbox.isEnabled()
    assert all(not button.isEnabled() for button in controls.export_buttons)
    assert controls.options == original

    controls.set_overlay_mode(False)
    assert not controls.overlay_mode
    assert controls.options == original
    assert all(not checkbox.isHidden() for checkbox in controls.option_checkboxes.values())


def test_explicit_export_buttons_emit_distinct_signals(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)
    spies = (
        QSignalSpy(controls.copy_png_requested),
        QSignalSpy(controls.save_png_requested),
        QSignalSpy(controls.copy_svg_requested),
        QSignalSpy(controls.save_svg_requested),
    )
    assert all(not button.isEnabled() for button in controls.export_buttons)
    controls.set_export_enabled(True)

    for button in controls.export_buttons:
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    assert [spy.count() for spy in spies] == [1, 1, 1, 1]

    controls.set_export_enabled(False)
    assert all(not button.isEnabled() for button in controls.export_buttons)


def test_controls_have_a_compact_fixed_height_hint(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)

    assert controls.sizePolicy().verticalPolicy().name == "Fixed"
    assert controls.sizeHint().height() <= 120
    assert controls.minimumSizeHint().height() <= 120


def test_set_options_rejects_mutable_or_mapping_inputs(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    controls = PlotControls()
    qtbot.addWidget(controls)

    with pytest.raises(TypeError, match="PlotOptions"):
        controls.set_options({})  # type: ignore[arg-type]
