"""Compact actions and pixel-area editor for the main window."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QToolBar, QWidget

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.ui.widgets import NoWheelDoubleSpinBox


class AnalyzerToolbar(QToolBar):
    """Expose the primary analysis workflow controls."""

    refresh_requested = Signal()
    include_subfolders_changed = Signal(bool)
    pixel_area_changed = Signal(float)
    export_csv_requested = Signal()
    export_plot_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(tr("Analysis"), parent)
        self.setObjectName("analysis_toolbar")
        self.setMovable(False)
        self.setFloatable(False)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        self.refresh_action = QAction(tr("Refresh"), self)
        self.refresh_action.setObjectName("refresh_action")
        self.refresh_action.triggered.connect(lambda _checked=False: self.refresh_requested.emit())

        self.include_subfolders_action = QAction(tr("Include subfolders"), self)
        self.include_subfolders_action.setObjectName("include_subfolders_action")
        self.include_subfolders_action.setCheckable(True)
        self.include_subfolders_action.setChecked(False)
        self.include_subfolders_action.toggled.connect(self.include_subfolders_changed.emit)

        self.pixel_area_label = QLabel(tr("Pixel area"), self)
        self.pixel_area_label.setObjectName("pixel_area_label")
        self.pixel_area_spin = NoWheelDoubleSpinBox(self)
        self.pixel_area_spin.setObjectName("pixel_area_spin")
        self.pixel_area_spin.setRange(0.000001, 100.0)
        self.pixel_area_spin.setDecimals(6)
        self.pixel_area_spin.setSingleStep(0.001)
        self.pixel_area_spin.setValue(0.049)
        self.pixel_area_spin.setSuffix(" cm²")
        self.pixel_area_spin.setKeyboardTracking(False)
        self.pixel_area_spin.setMinimumWidth(125)
        self.pixel_area_spin.setAccessibleName(tr("Pixel area in square centimeters"))
        self.pixel_area_label.setBuddy(self.pixel_area_spin)
        self.pixel_area_spin.valueChanged.connect(self.pixel_area_changed.emit)

        self.export_csv_action = QAction(tr("Export CSV"), self)
        self.export_csv_action.setObjectName("export_csv_action")
        self.export_csv_action.triggered.connect(
            lambda _checked=False: self.export_csv_requested.emit()
        )

        self.export_plot_action = QAction(tr("Export Plot"), self)
        self.export_plot_action.setObjectName("export_plot_action")
        self.export_plot_action.triggered.connect(
            lambda _checked=False: self.export_plot_requested.emit()
        )

        self.addAction(self.refresh_action)
        self.addAction(self.include_subfolders_action)
        self.addSeparator()
        self.addWidget(self.pixel_area_label)
        self.addWidget(self.pixel_area_spin)
        self.addSeparator()
        self.addAction(self.export_csv_action)
        self.addAction(self.export_plot_action)
