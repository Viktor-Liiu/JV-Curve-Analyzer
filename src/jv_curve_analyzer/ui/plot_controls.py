"""Compact, state-preserving controls for plot appearance and export actions."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions

_SINGLE_CURVE_OPTION_NAMES = (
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
)

_METRIC_OPTION_NAMES = (
    "show_metric_voc",
    "show_metric_jsc",
    "show_metric_ff",
    "show_metric_pce",
)


class PlotControls(QWidget):
    """Edit an immutable :class:`PlotOptions` snapshot and request clean exports.

    Overlay mode only changes control applicability. It deliberately leaves every
    checkbox value intact so that switching back to a single curve restores the
    user's single-curve choices.
    """

    options_changed = Signal(object)
    copy_png_requested = Signal()
    save_png_requested = Signal()
    copy_svg_requested = Signal()
    save_svg_requested = Signal()

    def __init__(
        self,
        options: PlotOptions = DEFAULT_PLOT_OPTIONS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("plot_controls")
        self.setAccessibleName(tr("Plot display and export controls"))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._restoring = False
        self._overlay_mode = False

        self.voc_marker_checkbox = self._checkbox(
            "Voc",
            "show_voc_marker",
            accessible_name=tr("Show Voc marker"),
        )
        self.jsc_marker_checkbox = self._checkbox(
            "Jsc",
            "show_jsc_marker",
            accessible_name=tr("Show Jsc marker"),
        )
        self.mpp_marker_checkbox = self._checkbox("MPP", "show_mpp_marker")
        self.pmax_area_checkbox = self._checkbox(
            "Pmax",
            "show_pmax_area",
            accessible_name=tr("Show Pmax area"),
        )
        self.ideal_rectangle_checkbox = self._checkbox("Voc × Jsc", "show_ideal_rectangle")
        self.legend_checkbox = self._checkbox(tr("Legend"), "show_legend")
        self.grid_checkbox = self._checkbox(tr("Grid"), "show_grid")

        self.show_metrics_checkbox = self._checkbox(
            tr("Show"),
            "show_metrics_box",
            accessible_name=tr("Show metrics"),
        )
        # A descriptive alias keeps the attribute parallel with PlotOptions.
        self.metrics_box_checkbox = self.show_metrics_checkbox
        self.metric_voc_checkbox = self._checkbox("Voc", "show_metric_voc")
        self.metric_jsc_checkbox = self._checkbox("Jsc", "show_metric_jsc")
        self.metric_ff_checkbox = self._checkbox("FF", "show_metric_ff")
        self.metric_pce_checkbox = self._checkbox("PCE", "show_metric_pce")
        self.transparent_background_checkbox = self._checkbox(
            tr("Transparent background"), "transparent_background"
        )

        self.option_checkboxes: dict[str, QCheckBox] = {
            checkbox.property("plotOptionName"): checkbox
            for checkbox in (
                self.voc_marker_checkbox,
                self.jsc_marker_checkbox,
                self.mpp_marker_checkbox,
                self.pmax_area_checkbox,
                self.ideal_rectangle_checkbox,
                self.legend_checkbox,
                self.grid_checkbox,
                self.show_metrics_checkbox,
                self.metric_voc_checkbox,
                self.metric_jsc_checkbox,
                self.metric_ff_checkbox,
                self.metric_pce_checkbox,
                self.transparent_background_checkbox,
            )
        }

        self.copy_png_button = self._action_button(tr("Copy PNG"), "copy_png_button")
        self.save_png_button = self._action_button(tr("Save PNG"), "save_png_button")
        self.copy_svg_button = self._action_button(tr("Copy SVG"), "copy_svg_button")
        self.save_svg_button = self._action_button(tr("Save SVG"), "save_svg_button")
        for button in self.export_buttons:
            quality = (
                "300 DPI"
                if button in (self.copy_png_button, self.save_png_button)
                else tr("vector")
            )
            button.setToolTip(
                tr(
                    "{action} at the current plot size ({quality}). "
                    "Resize the preview to change the output. The side table is excluded."
                ).format(action=button.text(), quality=quality)
            )
        self.copy_png_button.clicked.connect(lambda _checked=False: self.copy_png_requested.emit())
        self.save_png_button.clicked.connect(lambda _checked=False: self.save_png_requested.emit())
        self.copy_svg_button.clicked.connect(lambda _checked=False: self.copy_svg_requested.emit())
        self.save_svg_button.clicked.connect(lambda _checked=False: self.save_svg_requested.emit())
        self.set_export_enabled(False)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("compact_plot_control_tabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.control_tabs = self.tabs

        self.plot_tab = QWidget(self.tabs)
        self.plot_tab.setObjectName("plot_options_tab")
        plot_layout = QVBoxLayout(self.plot_tab)
        plot_layout.setContentsMargins(6, 2, 6, 3)
        plot_layout.setSpacing(1)
        plot_layout.addWidget(
            self._option_row(
                "Items",
                (
                    self.voc_marker_checkbox,
                    self.jsc_marker_checkbox,
                    self.mpp_marker_checkbox,
                ),
            )
        )
        plot_layout.addWidget(
            self._option_row(
                "Areas",
                (
                    self.pmax_area_checkbox,
                    self.ideal_rectangle_checkbox,
                ),
            )
        )
        plot_layout.addWidget(
            self._option_row(
                "View",
                (
                    self.legend_checkbox,
                    self.grid_checkbox,
                ),
            )
        )
        plot_layout.addWidget(
            self._option_row(
                "Metrics",
                (
                    self.show_metrics_checkbox,
                    self.metric_voc_checkbox,
                    self.metric_jsc_checkbox,
                    self.metric_ff_checkbox,
                    self.metric_pce_checkbox,
                ),
            )
        )
        plot_layout.addStretch(1)

        self.export_tab = QWidget(self.tabs)
        self.export_tab.setObjectName("plot_export_tab")
        export_layout = QGridLayout(self.export_tab)
        export_layout.setContentsMargins(6, 3, 6, 3)
        export_layout.setHorizontalSpacing(6)
        export_layout.setVerticalSpacing(2)
        for column, button in enumerate(self.export_buttons):
            export_layout.addWidget(button, 0, column)
        export_layout.addWidget(
            self.transparent_background_checkbox,
            1,
            0,
            1,
            len(self.export_buttons),
        )
        export_layout.setColumnStretch(len(self.export_buttons), 1)

        self.tabs.addTab(self.plot_tab, tr("Plot"))
        self.tabs.addTab(self.export_tab, tr("Export"))
        self.limits_tab: QWidget | None = None

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        main_layout.addWidget(self.tabs)

        self.set_options(options)

    @property
    def options(self) -> PlotOptions:
        """Return a new immutable snapshot of all checkbox values."""
        return PlotOptions(
            **{
                option_name: checkbox.isChecked()
                for option_name, checkbox in self.option_checkboxes.items()
            }
        )

    @property
    def overlay_mode(self) -> bool:
        """Whether single-curve-only controls are currently inapplicable."""
        return self._overlay_mode

    def set_options(self, options: PlotOptions) -> None:
        """Restore controls from ``options`` without emitting ``options_changed``."""
        if not isinstance(options, PlotOptions):
            raise TypeError("options must be a PlotOptions instance")

        self._restoring = True
        try:
            for option_name, checkbox in self.option_checkboxes.items():
                checkbox.setChecked(getattr(options, option_name))
        finally:
            self._restoring = False
        self._update_applicability()

    def set_overlay_mode(self, enabled: bool) -> None:
        """Show only controls that apply to an overlay, preserving all values."""
        self._overlay_mode = bool(enabled)
        self._update_applicability()

    def add_limits_tab(self, widget: QWidget) -> int:
        """Insert the shared limits widget before Export without nesting tabs."""
        existing_index = self.tabs.indexOf(widget)
        if existing_index >= 0:
            return existing_index
        self.limits_tab = widget
        return self.tabs.insertTab(max(1, self.tabs.count() - 1), widget, tr("Limits"))

    def set_export_enabled(self, enabled: bool) -> None:
        """Enable or disable all explicit clipboard and file export actions."""
        for button in self.export_buttons:
            button.setEnabled(enabled)

    @property
    def export_buttons(self) -> tuple[QPushButton, ...]:
        """The explicit export buttons, in their display order."""
        return (
            self.copy_png_button,
            self.save_png_button,
            self.copy_svg_button,
            self.save_svg_button,
        )

    def _checkbox(
        self,
        text: str,
        option_name: str,
        *,
        accessible_name: str | None = None,
    ) -> QCheckBox:
        checkbox = QCheckBox(text, self)
        checkbox.setObjectName(f"plot_option_{option_name}")
        checkbox.setProperty("plotOptionName", option_name)
        resolved_name = accessible_name or text
        checkbox.setAccessibleName(resolved_name)
        if resolved_name != text:
            checkbox.setToolTip(resolved_name)
        checkbox.toggled.connect(self._option_toggled)
        return checkbox

    def _action_button(self, text: str, object_name: str) -> QPushButton:
        button = QPushButton(text, self)
        button.setObjectName(object_name)
        button.setAccessibleName(text)
        button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(92)
        return button

    def _option_row(
        self,
        title: str,
        widgets: tuple[QWidget, ...],
    ) -> QWidget:
        row_widget = QWidget(self.plot_tab)
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        label = QLabel(tr(title), row_widget)
        label.setObjectName(f"plot_controls_{title.lower()}_label")
        label.setMinimumWidth(48)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        row_layout.addWidget(label)
        for widget in widgets:
            row_layout.addWidget(widget)
        row_layout.addStretch(1)
        return row_widget

    def _option_toggled(self, _checked: bool) -> None:
        self._update_applicability()
        if not self._restoring:
            self.options_changed.emit(self.options)

    def _update_applicability(self) -> None:
        single_curve_enabled = not self._overlay_mode
        for option_name in _SINGLE_CURVE_OPTION_NAMES:
            checkbox = self.option_checkboxes[option_name]
            checkbox.setVisible(single_curve_enabled)

        metrics_enabled = single_curve_enabled and self.show_metrics_checkbox.isChecked()
        for option_name in _METRIC_OPTION_NAMES:
            self.option_checkboxes[option_name].setEnabled(metrics_enabled)


# A verbose alias is convenient at integration sites without creating another type.
PlotControlsWidget = PlotControls


__all__ = ["PlotControls", "PlotControlsWidget"]
