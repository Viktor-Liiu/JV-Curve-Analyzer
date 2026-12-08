"""Regression coverage for responsive layout and high-frequency UI events."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from PySide6.QtCore import QByteArray, QPoint, QRect, QSettings, Qt
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QWidget

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.plotting import plot_renderer
from jv_curve_analyzer.plotting.plot_limits import EffectivePlotLimits, PlotLimits
from jv_curve_analyzer.plotting.plot_options import PlotOptions
from jv_curve_analyzer.services.settings_service import (
    CURRENT_UI_LAYOUT_VERSION,
    DETAIL_SPLITTER_STATE_KEY,
    DETAILS_EXPANDED_KEY,
    DETAILS_LAST_EXPANDED_HEIGHT_KEY,
    UI_LAYOUT_VERSION_KEY,
    SettingsService,
)
from jv_curve_analyzer.ui.detail_panel import (
    DETAILS_BODY_MAXIMUM_HEIGHT,
    DETAILS_BODY_MINIMUM_HEIGHT,
    DETAILS_BODY_PREFERRED_HEIGHT,
    DETAILS_HEADER_HEIGHT,
    DETAILS_LAYOUT_SPACING,
    PLOT_MINIMUM_HEIGHT,
    VERY_COMPACT_EXPANDED_PLOT_MINIMUM_HEIGHT,
    DetailPanel,
    ResponsiveMode,
)
from jv_curve_analyzer.ui.main_window import (
    SETTINGS_SAVE_DEBOUNCE_MS,
    MainWindow,
)
from jv_curve_analyzer.ui.widgets.matplotlib_canvas import RESIZE_DRAW_DEBOUNCE_MS

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


@pytest.mark.parametrize(
    ("window_size", "expected_mode"),
    (
        ((1920, 1080), ResponsiveMode.NORMAL),
        ((1600, 900), ResponsiveMode.NORMAL),
        ((1440, 900), ResponsiveMode.NORMAL),
        ((1366, 768), ResponsiveMode.COMPACT),
        ((1280, 720), ResponsiveMode.COMPACT),
        ((1600, 1000), ResponsiveMode.NORMAL),
        ((1400, 800), ResponsiveMode.NORMAL),
        ((1200, 700), ResponsiveMode.COMPACT),
        ((1100, 600), ResponsiveMode.VERY_COMPACT),
        ((1000, 520), ResponsiveMode.VERY_COMPACT),
    ),
)
def test_right_panel_layout_never_overlaps_and_keeps_controls_reachable(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    window_size: tuple[int, int],
    expected_mode: ResponsiveMode,
) -> None:
    width, height = window_size
    settings = QSettings(
        str(tmp_path / f"layout-{width}x{height}.ini"),
        QSettings.Format.IniFormat,
    )
    settings.clear()
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.resize(width, height)
    window.show()
    qtbot.waitUntil(lambda: window.detail_panel.responsive_mode is expected_mode)
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    window.detail_panel.show_records((record,))
    qtbot.wait(20)

    panel = window.detail_panel
    canvas = panel.plot_widget.canvas
    canvas_rect = _rect_in_ancestor(canvas, panel)
    controls_rect = _rect_in_ancestor(panel.plot_controls, panel)
    details_rect = _rect_in_ancestor(panel.details_container, panel)

    assert not canvas_rect.intersects(controls_rect)
    assert not canvas_rect.intersects(details_rect)
    canvas.draw()
    assert panel.plot_widget.axes is not None
    _assert_axis_labels_are_inside_figure(panel.plot_widget.axes, canvas.figure)
    assert panel.plot_page.height() > panel.details_container.height()
    assert panel.plot_stack.height() > panel.plot_controls.height()
    assert panel.plot_controls.height() == panel.plot_controls.sizeHint().height()
    assert panel.plot_controls.parentWidget() is panel.plot_page
    assert panel.plot_widget.parentWidget() is panel.plot_stack
    assert [panel.plot_controls.tabs.tabText(index) for index in range(3)] == [
        "Plot",
        "Limits",
        "Export",
    ]

    if height >= 600:
        assert canvas.height() >= PLOT_MINIMUM_HEIGHT

    panel.plot_controls.tabs.setCurrentWidget(panel.axis_limits_controls)
    qtbot.wait(1)
    _assert_visible_controls_are_contained(
        window,
        panel.plot_controls,
        (panel.axis_limits_controls.apply_button, panel.axis_limits_controls.auto_button),
    )

    panel.plot_controls.tabs.setCurrentWidget(panel.plot_controls.export_tab)
    qtbot.wait(1)
    _assert_visible_controls_are_contained(
        window,
        panel.plot_controls,
        panel.plot_controls.export_buttons,
    )

    panel.plot_controls.tabs.setCurrentWidget(panel.plot_controls.plot_tab)
    qtbot.wait(1)
    _assert_visible_controls_are_contained(
        window,
        panel.plot_controls,
        tuple(panel.plot_controls.option_checkboxes.values()),
    )
    _assert_visible_controls_are_contained(
        window,
        panel.details_container,
        (panel.details_toggle,),
    )

    if expected_mode is ResponsiveMode.NORMAL:
        assert panel.details_expanded
        plot_height, details_height = panel.splitter.sizes()
        assert DETAILS_BODY_MINIMUM_HEIGHT <= panel.details_stack.height()
        assert panel.details_stack.height() <= DETAILS_BODY_MAXIMUM_HEIGHT
        assert details_height == (
            DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + panel.details_stack.height()
        )
        assert plot_height > details_height
    else:
        assert not panel.details_expanded
        assert panel.details_container.height() == DETAILS_HEADER_HEIGHT

    overlay_record = replace(
        record,
        absolute_path=Path("C:/responsive-probe/overlay-copy.csv"),
        relative_path=Path("overlay-copy.csv"),
        display_name="overlay-copy.csv",
    )
    panel.show_records((record, overlay_record))
    qtbot.wait(20)
    overlay_canvas = panel.overlay_plot_widget.canvas
    overlay_canvas_rect = _rect_in_ancestor(overlay_canvas, panel)
    assert not overlay_canvas_rect.intersects(controls_rect)
    assert not overlay_canvas_rect.intersects(details_rect)
    overlay_canvas.draw()
    assert panel.overlay_plot_widget.axes is not None
    _assert_axis_labels_are_inside_figure(
        panel.overlay_plot_widget.axes,
        overlay_canvas.figure,
    )
    window.close()


def test_explicit_details_preference_is_usable_at_1000_by_520(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
) -> None:
    settings = QSettings(str(tmp_path / "minimum-expanded.ini"), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.resize(1000, 520)
    window.show()
    qtbot.waitUntil(lambda: window.detail_panel.responsive_mode is ResponsiveMode.VERY_COMPACT)
    base = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    record = replace(
        base,
        warnings=tuple(f"Detailed warning line {index}." for index in range(100)),
    )
    panel = window.detail_panel
    panel.show_records((record,))
    panel.details_widget.tabs.setCurrentWidget(panel.details_widget.warnings_tab)

    assert not panel.details_expanded
    qtbot.mouseClick(panel.details_toggle, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: panel.details_expanded)
    qtbot.waitUntil(lambda: panel.details_scroll.verticalScrollBar().maximum() > 0)

    plot_height, details_height = panel.splitter.sizes()
    assert panel.details_toggle.isChecked()
    assert panel.details_stack.isVisibleTo(panel)
    assert panel.details_stack.height() >= DETAILS_BODY_MINIMUM_HEIGHT
    assert details_height >= (
        DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + DETAILS_BODY_MINIMUM_HEIGHT
    )
    assert panel.plot_stack.minimumHeight() == VERY_COMPACT_EXPANDED_PLOT_MINIMUM_HEIGHT
    assert panel.plot_stack.height() >= VERY_COMPACT_EXPANDED_PLOT_MINIMUM_HEIGHT
    assert plot_height > details_height
    assert not _rect_in_ancestor(panel.plot_page, panel).intersects(
        _rect_in_ancestor(panel.details_container, panel)
    )
    window.close()


def test_details_collapse_restores_drag_height_without_rebuilding_plot(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    panel = DetailPanel()
    qtbot.addWidget(panel)
    panel.resize(700, 760)
    panel.show()
    panel.show_records((record,))
    qtbot.wait(20)
    desired_section = DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + 220
    available = sum(panel.splitter.sizes())
    panel.splitter.setSizes([available - desired_section, desired_section])
    qtbot.wait(10)
    expanded_body_height = panel.details_stack.height()
    assert DETAILS_BODY_MINIMUM_HEIGHT <= expanded_body_height <= DETAILS_BODY_MAXIMUM_HEIGHT

    plot_rebuilds: list[object] = []
    monkeypatch.setattr(
        panel.plot_widget,
        "_draw_record",
        lambda record_object: plot_rebuilds.append(record_object),
    )

    qtbot.mouseClick(panel.details_toggle, Qt.MouseButton.LeftButton)

    assert not panel.details_expanded
    assert panel.details_toggle.isVisibleTo(panel)
    assert not panel.details_stack.isVisibleTo(panel)
    assert panel.details_container.height() == DETAILS_HEADER_HEIGHT
    assert panel.splitter.sizes()[1] == DETAILS_HEADER_HEIGHT
    assert panel.last_expanded_body_height == expanded_body_height

    qtbot.mouseClick(panel.details_toggle, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: panel.details_stack.height() == expanded_body_height)

    expanded_sizes = panel.splitter.sizes()
    for tab in (
        panel.details_widget.metrics_tab,
        panel.details_widget.measurement_tab,
        panel.details_widget.warnings_tab,
    ):
        panel.details_widget.tabs.setCurrentWidget(tab)
        qtbot.wait(1)
        assert panel.splitter.sizes() == expanded_sizes

    assert panel.details_expanded
    assert plot_rebuilds == []
    panel.close()


def test_selection_changes_never_override_a_collapsed_details_preference(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    first = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    second = replace(
        first,
        absolute_path=REFERENCE_CURVE.with_name("overlay-copy.csv"),
        relative_path=Path("overlay-copy.csv"),
        display_name="overlay-copy.csv",
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)
    panel.resize(700, 760)
    panel.show()
    qtbot.mouseClick(panel.details_toggle, Qt.MouseButton.LeftButton)

    panel.show_records((first,))
    panel.show_records((first, second))
    panel.show_empty()

    assert panel.details_user_preference is False
    assert not panel.details_expanded
    assert not panel.details_stack.isVisibleTo(panel)
    assert panel.splitter.sizes()[1] == DETAILS_HEADER_HEIGHT
    panel.close()


def test_rapid_resize_is_render_analysis_limit_and_sync_safe(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = QSettings(str(tmp_path / "resize.ini"), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.resize(1400, 800)
    window.show()
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    window.detail_panel.show_records((record,))
    qtbot.wait(RESIZE_DRAW_DEBOUNCE_MS + 75)
    window.settings_save_timer.stop()

    canvas = window.detail_panel.plot_widget.canvas
    starting_flush_count = canvas.resize_flush_count
    full_renders: list[object] = []
    resize_draws: list[object] = []
    analysis_calls: list[object] = []
    auto_limit_updates: list[object] = []
    limit_recomputations: list[object] = []
    settings_syncs: list[object] = []

    monkeypatch.setattr(
        window.detail_panel.plot_widget,
        "_draw_record",
        lambda record_object: full_renders.append(record_object),
    )
    monkeypatch.setattr(
        canvas,
        "draw_idle",
        lambda: resize_draws.append(canvas),
    )
    monkeypatch.setattr(
        window.analysis_service,
        "analyze_folder",
        lambda *args, **kwargs: analysis_calls.append((args, kwargs)),
    )
    monkeypatch.setattr(
        window.detail_panel.axis_limits_controls,
        "update_effective_limits",
        lambda limits: auto_limit_updates.append(limits),
    )
    original_calculate_limits = plot_renderer.calculate_plot_limits

    def counted_limit_calculation(*args: object, **kwargs: object) -> EffectivePlotLimits:
        limit_recomputations.append((args, kwargs))
        return original_calculate_limits(*args, **kwargs)

    monkeypatch.setattr(plot_renderer, "calculate_plot_limits", counted_limit_calculation)
    original_sync = window.settings_service.sync

    def counted_sync() -> None:
        settings_syncs.append(window.size())
        original_sync()

    monkeypatch.setattr(window.settings_service, "sync", counted_sync)

    for index in range(36):
        window.resize(
            1100 + (index % 7) * 24,
            560 + (index % 9) * 17,
        )
        QApplication.processEvents()

    assert full_renders == []
    assert analysis_calls == []
    assert auto_limit_updates == []
    assert limit_recomputations == []
    assert settings_syncs == []

    qtbot.wait(RESIZE_DRAW_DEBOUNCE_MS + 100)

    assert 1 <= len(resize_draws) <= 2
    assert 1 <= canvas.resize_flush_count - starting_flush_count <= 2
    assert canvas._flushed_resize_generation == canvas._resize_generation
    assert full_renders == []
    assert analysis_calls == []
    assert auto_limit_updates == []
    assert limit_recomputations == []
    assert settings_syncs == []

    qtbot.waitUntil(lambda: len(settings_syncs) == 1, timeout=SETTINGS_SAVE_DEBOUNCE_MS + 500)
    qtbot.wait(50)
    assert len(settings_syncs) == 1
    window.close()


def test_auto_limit_values_are_signal_blocked_but_manual_apply_renders_once(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = DetailPanel()
    qtbot.addWidget(panel)
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    panel.show_records((record,))
    controls = panel.axis_limits_controls
    value_spies = tuple(QSignalSpy(spinbox.valueChanged) for spinbox in controls.spin_boxes)
    limits_spy = QSignalSpy(controls.limits_changed)
    render_calls: list[PlotLimits] = []
    status_refreshes: list[object] = []
    original_set_plot_limits = panel.plot_widget.set_plot_limits
    original_update_status = controls._update_mode_status

    def counted_set_plot_limits(plot_limits: PlotLimits) -> None:
        render_calls.append(plot_limits)
        original_set_plot_limits(plot_limits)

    def counted_status_refresh() -> None:
        status_refreshes.append(controls.plot_limits)
        original_update_status()

    monkeypatch.setattr(panel.plot_widget, "set_plot_limits", counted_set_plot_limits)
    monkeypatch.setattr(controls, "_update_mode_status", counted_status_refresh)

    automatic_values = EffectivePlotLimits(-0.35, 1.25, -47.0, 39.0)
    controls.update_effective_limits(automatic_values)

    assert all(spy.count() == 0 for spy in value_spies)
    assert limits_spy.count() == 0
    assert render_calls == []
    assert status_refreshes == [PlotLimits.auto_limits()]
    assert controls.plot_limits == PlotLimits.auto_limits()

    manual_values = (-0.5, 1.5, -50.0, 45.0)
    for spinbox, value in zip(controls.spin_boxes, manual_values, strict=True):
        spinbox.setValue(value)
    qtbot.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)

    expected = PlotLimits.manual(*manual_values)
    assert limits_spy.count() == 1
    assert limits_spy.at(0) == [expected]
    assert render_calls == [expected]
    assert controls.plot_limits == expected


def test_settings_schema_round_trips_layout_version_and_details_preference(
    tmp_path: Path,
) -> None:
    settings_path = tmp_path / "layout-schema.ini"
    service = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))

    assert service.layout_version() == 0
    assert service.details_expanded_preference() is None
    assert service.details_last_expanded_height() is None

    service.settings.setValue(UI_LAYOUT_VERSION_KEY, "invalid")
    service.settings.setValue(DETAILS_EXPANDED_KEY, "invalid")
    service.settings.setValue(DETAILS_LAST_EXPANDED_HEIGHT_KEY, "invalid")
    assert service.layout_version() == 0
    assert service.details_expanded_preference() is None
    assert service.details_last_expanded_height() is None

    service.set_layout_version()
    service.set_details_expanded_preference(False)
    service.set_details_last_expanded_height(220)
    service.sync()
    reopened = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert reopened.layout_version() == CURRENT_UI_LAYOUT_VERSION
    assert reopened.details_expanded_preference() is False
    assert reopened.details_last_expanded_height() == 220

    reopened.set_details_expanded_preference(None)
    assert reopened.details_expanded_preference() is None
    with pytest.raises(ValueError, match="cannot be negative"):
        reopened.set_layout_version(-1)


def test_plot_options_are_staged_until_one_coalesced_settings_save(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings_path = tmp_path / "coalesced-plot-options.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.show()
    writes: list[PlotOptions] = []
    syncs: list[object] = []
    original_set_plot_options = window.settings_service.set_plot_options
    original_sync = window.settings_service.sync

    def counted_set_plot_options(options: PlotOptions) -> None:
        writes.append(options)
        original_set_plot_options(options)

    def counted_sync() -> None:
        syncs.append(window.size())
        original_sync()

    monkeypatch.setattr(
        window.settings_service,
        "set_plot_options",
        counted_set_plot_options,
    )
    monkeypatch.setattr(window.settings_service, "sync", counted_sync)
    window.settings_save_timer.stop()

    for index in range(20):
        window.detail_panel.plot_controls.grid_checkbox.setChecked(index % 2 == 0)
        QApplication.processEvents()

    assert writes == []
    assert syncs == []
    assert window.settings_save_timer.isActive()

    qtbot.waitUntil(lambda: len(syncs) == 1, timeout=SETTINGS_SAVE_DEBOUNCE_MS + 500)
    assert len(writes) == 1
    assert not writes[0].show_grid
    assert (
        not SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
        .plot_options()
        .show_grid
    )
    window.close()


def test_close_flushes_layout_and_details_preference_before_debounce(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings_path = tmp_path / "close-persistence.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.resize(1400, 800)
    window.show()
    qtbot.wait(20)
    sync_calls: list[object] = []
    original_sync = window.settings_service.sync

    def counted_sync() -> None:
        sync_calls.append(window.size())
        original_sync()

    monkeypatch.setattr(window.settings_service, "sync", counted_sync)
    window.settings_save_timer.stop()
    qtbot.mouseClick(window.detail_panel.details_toggle, Qt.MouseButton.LeftButton)
    window.resize(1375, 775)

    assert window.settings_save_timer.isActive()
    assert window.settings_service.details_expanded_preference() is False
    assert sync_calls == []

    window.close()

    assert sync_calls == [window.size()]
    reopened_service = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert reopened_service.main_window_geometry() is not None
    assert reopened_service.horizontal_splitter_state() is not None
    assert reopened_service.detail_splitter_state() is not None
    assert reopened_service.layout_version() == CURRENT_UI_LAYOUT_VERSION
    assert reopened_service.details_expanded_preference() is False
    assert (
        reopened_service.details_last_expanded_height()
        == window.detail_panel.last_expanded_body_height
    )

    reopened = MainWindow(
        settings=QSettings(str(settings_path), QSettings.Format.IniFormat),
        diagnostics=False,
    )
    qtbot.addWidget(reopened)
    assert reopened.detail_panel.details_user_preference is False
    assert not reopened.detail_panel.details_expanded
    reopened.close()


@pytest.mark.parametrize(
    ("stored_height", "expected_height"),
    (
        (222, 222),
        (DETAILS_BODY_MINIMUM_HEIGHT - 1, DETAILS_BODY_PREFERRED_HEIGHT),
        ("invalid", DETAILS_BODY_PREFERRED_HEIGHT),
    ),
)
def test_main_window_defers_detail_splitter_validation_until_visible(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stored_height: object,
    expected_height: int,
) -> None:
    settings = QSettings(str(tmp_path / "deferred-restore.ini"), QSettings.Format.IniFormat)
    settings.clear()
    settings.setValue(UI_LAYOUT_VERSION_KEY, CURRENT_UI_LAYOUT_VERSION)
    settings.setValue(DETAILS_EXPANDED_KEY, True)
    settings.setValue(DETAILS_LAST_EXPANDED_HEIGHT_KEY, stored_height)
    settings.setValue(DETAIL_SPLITTER_STATE_KEY, QByteArray(b"invalid-splitter-state"))
    settings.sync()
    validation_visibility: list[bool] = []
    original_validate = DetailPanel._validate_restored_splitter_sizes

    def counted_validate(panel: DetailPanel) -> bool:
        validation_visibility.append(panel.isVisible())
        return original_validate(panel)

    monkeypatch.setattr(
        DetailPanel,
        "_validate_restored_splitter_sizes",
        counted_validate,
    )
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)

    assert validation_visibility == []
    assert window.detail_panel._splitter_restore_pending_validation
    assert window.detail_panel._pending_splitter_state is not None

    window.resize(1400, 850)
    window.show()
    qtbot.waitUntil(lambda: not window.detail_panel._splitter_restore_pending_validation)

    assert validation_visibility == [True]
    assert window.detail_panel.details_expanded
    assert window.detail_panel.last_expanded_body_height == expected_height
    assert window.detail_panel.details_stack.height() == expected_height
    window.close()


@pytest.mark.parametrize(
    ("stored_version", "expected_restore_calls"),
    (
        (CURRENT_UI_LAYOUT_VERSION - 1, 0),
        (CURRENT_UI_LAYOUT_VERSION, 1),
    ),
)
def test_layout_migration_and_invalid_state_choose_safe_defaults(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stored_version: int,
    expected_restore_calls: int,
) -> None:
    settings = QSettings(
        str(tmp_path / f"migration-{stored_version}.ini"),
        QSettings.Format.IniFormat,
    )
    settings.clear()
    settings.setValue(UI_LAYOUT_VERSION_KEY, stored_version)
    settings.setValue(DETAIL_SPLITTER_STATE_KEY, QByteArray(b"invalid-splitter-state"))
    settings.sync()
    restore_calls: list[object] = []
    original_restore = DetailPanel.restore_splitter_state_safely

    def counted_restore(panel: DetailPanel, state: object) -> bool:
        restore_calls.append(state)
        return original_restore(panel, state)

    monkeypatch.setattr(DetailPanel, "restore_splitter_state_safely", counted_restore)
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.resize(1400, 800)
    window.show()
    qtbot.wait(20)

    assert len(restore_calls) == expected_restore_calls
    plot_height, details_height = window.detail_panel.splitter.sizes()
    minimum_plot_section = (
        window.detail_panel.plot_stack.minimumHeight()
        + window.detail_panel.plot_controls.sizeHint().height()
    )
    assert plot_height >= minimum_plot_section
    assert plot_height > details_height
    assert (
        DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + DETAILS_BODY_MINIMUM_HEIGHT
        <= details_height
        <= DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + DETAILS_BODY_MAXIMUM_HEIGHT
    )
    assert window.detail_panel.details_stack.height() >= DETAILS_BODY_MINIMUM_HEIGHT
    window.close()


def _rect_in_ancestor(widget: QWidget, ancestor: QWidget) -> QRect:
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


def _assert_visible_controls_are_contained(
    window: QWidget,
    container: QWidget,
    controls: tuple[QWidget, ...],
) -> None:
    container_bounds = QRect(QPoint(0, 0), container.size())
    for control in controls:
        if not control.isVisibleTo(window):
            continue
        assert control.width() > 0
        assert control.height() > 0
        assert container_bounds.contains(_rect_in_ancestor(control, container))


def _assert_axis_labels_are_inside_figure(axes: Axes, figure: Figure) -> None:
    renderer = figure.canvas.get_renderer()
    figure_bounds = figure.bbox
    for label in (axes.xaxis.label, axes.yaxis.label):
        bounds = label.get_window_extent(renderer)
        assert bounds.x0 >= figure_bounds.x0 - 1.0
        assert bounds.y0 >= figure_bounds.y0 - 1.0
        assert bounds.x1 <= figure_bounds.x1 + 1.0
        assert bounds.y1 <= figure_bounds.y1 + 1.0
