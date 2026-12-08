"""Editors that do not change value from accidental mouse-wheel input."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QSpinBox,
    QStyle,
    QStyleOptionComboBox,
    QWidget,
)


class NoWheelComboBox(QComboBox):
    """Combo box that never changes selection from a wheel event."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        arrow_rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxArrow,
            self,
        )
        if not arrow_rect.isValid():
            return

        center = arrow_rect.center()
        half_width = max(3.0, min(4.5, arrow_rect.width() / 5.0))
        half_height = max(2.0, min(3.0, arrow_rect.height() / 7.0))
        color_group = (
            self.palette().currentColorGroup() if self.isEnabled() else QPalette.ColorGroup.Disabled
        )
        color = self.palette().color(color_group, QPalette.ColorRole.ButtonText)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(color, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(
            QPolygonF(
                (
                    QPointF(center.x() - half_width, center.y() - half_height),
                    QPointF(center.x(), center.y() + half_height),
                    QPointF(center.x() + half_width, center.y() - half_height),
                )
            )
        )

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        _scroll_parent_area(self, event)


class NoWheelSpinBox(QSpinBox):
    """Integer spin box that never changes value from a wheel event."""

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        _scroll_parent_area(self, event)


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    """Floating-point spin box that never changes value from a wheel event."""

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        _scroll_parent_area(self, event)


def _scroll_parent_area(widget: QWidget, event: QWheelEvent) -> None:
    """Forward wheel motion to the nearest scroll area without editing a value."""
    scroll_area = _nearest_scroll_area(widget)
    if scroll_area is None:
        event.accept()
        return

    pixel_delta = event.pixelDelta().y()
    if pixel_delta:
        scroll_bar = scroll_area.verticalScrollBar()
        scroll_bar.setValue(scroll_bar.value() - pixel_delta)
        event.accept()
        return

    angle_delta = event.angleDelta().y()
    if angle_delta:
        scroll_bar = scroll_area.verticalScrollBar()
        lines = max(1, QApplication.wheelScrollLines())
        single_step = max(1, scroll_bar.singleStep())
        scroll_amount = int(angle_delta / 120 * lines * single_step)
        if scroll_amount == 0:
            scroll_amount = single_step if angle_delta > 0 else -single_step
        scroll_bar.setValue(scroll_bar.value() - scroll_amount)
    event.accept()


def _nearest_scroll_area(widget: QWidget) -> QAbstractScrollArea | None:
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QAbstractScrollArea):
            return parent
        parent = parent.parentWidget()
    return None
