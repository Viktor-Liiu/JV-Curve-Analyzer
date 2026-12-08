"""Compact manual/automatic plot-axis controls."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.plot_limits import (
    DEFAULT_PLOT_LIMITS,
    EffectivePlotLimits,
    PlotLimits,
)
from jv_curve_analyzer.services.performance_monitor import measure_performance
from jv_curve_analyzer.ui.widgets.no_wheel import NoWheelDoubleSpinBox

_BOUND_MINIMUM = -sys.float_info.max
_BOUND_MAXIMUM = sys.float_info.max


class AxisLimitsControls(QWidget):
    """Edit display-only axes bounds without triggering scientific analysis."""

    limits_changed = Signal(object)

    def __init__(
        self,
        plot_limits: PlotLimits = DEFAULT_PLOT_LIMITS,
        parent: QWidget | None = None,
        *,
        last_manual_limits: PlotLimits | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(plot_limits, PlotLimits):
            raise TypeError("plot_limits must be a PlotLimits instance")
        if last_manual_limits is not None and (
            not isinstance(last_manual_limits, PlotLimits) or last_manual_limits.auto
        ):
            raise ValueError("last_manual_limits must contain validated manual bounds")

        self.setObjectName("axis_limits_controls")
        self.setAccessibleName(tr("Plot axis limits"))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._plot_limits = plot_limits
        self._last_manual_limits = last_manual_limits
        self._effective_auto_limits: EffectivePlotLimits | None = None

        self.x_min_spin = self._spinbox("X minimum in volts", decimals=4, step=0.01)
        self.x_max_spin = self._spinbox("X maximum in volts", decimals=4, step=0.01)
        self.y_min_spin = self._spinbox(
            "Y minimum in milliamperes per square centimetre",
            decimals=3,
            step=0.1,
        )
        self.y_max_spin = self._spinbox(
            "Y maximum in milliamperes per square centimetre",
            decimals=3,
            step=0.1,
        )
        self.apply_button = QPushButton(tr("Apply Limits"), self)
        self.apply_button.setObjectName("apply_axis_limits_button")
        self.apply_button.setAccessibleName(tr("Apply manual axis limits"))
        self.apply_button.setMinimumWidth(96)
        self.auto_button = QPushButton(tr("Auto Limits"), self)
        self.auto_button.setObjectName("auto_axis_limits_button")
        self.auto_button.setAccessibleName(tr("Restore automatic axis limits"))
        self.auto_button.setMinimumWidth(96)
        self.apply_button.clicked.connect(self._apply_manual_limits)
        self.auto_button.clicked.connect(self._activate_auto_limits)

        self.validation_label = QLabel(self)
        self.validation_label.setObjectName("axis_limits_status")
        self.validation_label.setWordWrap(False)
        self.validation_label.setAccessibleName(tr("Axis limits status"))
        self.validation_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Fixed,
        )

        layout = QGridLayout(self)
        layout.setContentsMargins(6, 2, 6, 3)
        layout.setHorizontalSpacing(5)
        layout.setVerticalSpacing(2)
        layout.addWidget(self._field_label(tr("X min"), self.x_min_spin), 0, 0)
        layout.addWidget(self.x_min_spin, 0, 1)
        layout.addWidget(self._field_label(tr("X max"), self.x_max_spin), 0, 2)
        layout.addWidget(self.x_max_spin, 0, 3)
        layout.addWidget(self.apply_button, 0, 4)
        layout.addWidget(self._field_label(tr("Y min"), self.y_min_spin), 1, 0)
        layout.addWidget(self.y_min_spin, 1, 1)
        layout.addWidget(self._field_label(tr("Y max"), self.y_max_spin), 1, 2)
        layout.addWidget(self.y_max_spin, 1, 3)
        layout.addWidget(self.auto_button, 1, 4)
        layout.addWidget(self.validation_label, 2, 0, 1, 5)
        layout.setColumnStretch(5, 1)

        initial_values = plot_limits if not plot_limits.auto else last_manual_limits
        if initial_values is None:
            initial_values = PlotLimits.manual(-0.1, 1.2, -5.0, 30.0)
        self._populate(initial_values)
        self._update_mode_status()

    @property
    def plot_limits(self) -> PlotLimits:
        """Return the current immutable auto/manual state."""
        return self._plot_limits

    @property
    def last_manual_limits(self) -> PlotLimits | None:
        """Return the last validated manual values retained by the controls."""
        return self._last_manual_limits

    @property
    def spin_boxes(self) -> tuple[NoWheelDoubleSpinBox, ...]:
        return (
            self.x_min_spin,
            self.x_max_spin,
            self.y_min_spin,
            self.y_max_spin,
        )

    def set_plot_limits(self, plot_limits: PlotLimits) -> None:
        """Restore state without emitting a user-change signal."""
        if not isinstance(plot_limits, PlotLimits):
            raise TypeError("plot_limits must be a PlotLimits instance")
        self._plot_limits = plot_limits
        if not plot_limits.auto:
            self._last_manual_limits = plot_limits
            self._populate(plot_limits)
        self._update_mode_status()

    def update_effective_limits(self, limits: EffectivePlotLimits | None) -> None:
        """Display the concrete bounds calculated for the current auto preview."""
        if limits is None or not self._plot_limits.auto:
            return
        with measure_performance("axis_limit_update", mode="automatic"):
            self._effective_auto_limits = limits
            self._populate(
                PlotLimits.manual(
                    limits.x_min,
                    limits.x_max,
                    limits.y_min,
                    limits.y_max,
                )
            )
            self._update_mode_status()

    def _apply_manual_limits(self, _checked: bool = False) -> None:
        try:
            limits = PlotLimits.manual(
                self.x_min_spin.value(),
                self.x_max_spin.value(),
                self.y_min_spin.value(),
                self.y_max_spin.value(),
            )
        except ValueError as error:
            self._set_status(tr(str(error)), error=True)
            return
        self._plot_limits = limits
        self._last_manual_limits = limits
        self._update_mode_status()
        self.limits_changed.emit(limits)

    def _activate_auto_limits(self, _checked: bool = False) -> None:
        if self._plot_limits.auto:
            if self._effective_auto_limits is not None:
                self._populate(
                    PlotLimits.manual(
                        self._effective_auto_limits.x_min,
                        self._effective_auto_limits.x_max,
                        self._effective_auto_limits.y_min,
                        self._effective_auto_limits.y_max,
                    )
                )
            self._update_mode_status()
            return
        self._plot_limits = PlotLimits.auto_limits()
        self._update_mode_status()
        self.limits_changed.emit(self._plot_limits)

    def _populate(self, limits: PlotLimits) -> None:
        effective = limits.to_effective()
        if effective is None:
            return
        values = (
            effective.x_min,
            effective.x_max,
            effective.y_min,
            effective.y_max,
        )
        blockers = tuple(QSignalBlocker(spinbox) for spinbox in self.spin_boxes)
        try:
            for spinbox, value in zip(self.spin_boxes, values, strict=True):
                spinbox.setValue(value)
        finally:
            del blockers

    def _update_mode_status(self) -> None:
        if self._plot_limits.auto:
            self._set_status(tr("Automatic limits are active."), error=False)
        else:
            self._set_status(tr("Manual limits are active."), error=False)

    def _set_status(self, message: str, *, error: bool) -> None:
        self.validation_label.setText(
            tr("{message}  Units: X in V; Y in mA cm⁻²").format(message=message)
        )
        self.validation_label.setToolTip(self.validation_label.text())
        self.validation_label.setProperty("validationError", error)
        self.validation_label.setStyleSheet("color: #b42318;" if error else "")

    def _spinbox(
        self,
        accessible_name: str,
        *,
        decimals: int,
        step: float,
    ) -> NoWheelDoubleSpinBox:
        spinbox = NoWheelDoubleSpinBox(self)
        spinbox.setObjectName(accessible_name.lower().replace(" ", "_"))
        spinbox.setAccessibleName(tr(accessible_name))
        spinbox.setToolTip(tr(accessible_name))
        spinbox.setDecimals(decimals)
        spinbox.setRange(_BOUND_MINIMUM, _BOUND_MAXIMUM)
        spinbox.setSingleStep(step)
        spinbox.setKeyboardTracking(False)
        # QDoubleSpinBox otherwise derives a very wide minimum from the broad
        # numerical range. A fixed editor width keeps this row usable in the
        # resizable right pane while keyboard entry still accepts every value.
        spinbox.setFixedWidth(82)
        return spinbox

    def _field_label(
        self,
        label_text: str,
        spinbox: NoWheelDoubleSpinBox,
    ) -> QLabel:
        label = QLabel(label_text, self)
        label.setBuddy(spinbox)
        label.setWordWrap(False)
        return label


__all__ = ["AxisLimitsControls"]
