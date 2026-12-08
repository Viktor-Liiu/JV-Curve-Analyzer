"""Summary and compact metrics table for a multi-curve overlay."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGridLayout,
    QGroupBox,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.formatting import format_pce
from jv_curve_analyzer.core.overlay import OverlayPlan, OverlaySummary, build_overlay_summary
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.models.overlay_metrics_table_model import (
    OverlayMetricColumn,
    OverlayMetricsTableModel,
)


class OverlayDetailsWidget(QWidget):
    """Present complete selection statistics without changing the table selection."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("overlay_details_widget")
        self._current_plan: OverlayPlan | None = None
        self._current_summary: OverlaySummary | None = None
        self.summary_labels: dict[str, QLabel] = {}

        self.notice_label = QLabel(self)
        self.notice_label.setObjectName("overlay_preview_notice")
        self.notice_label.setWordWrap(True)
        notice_font = self.notice_label.font()
        notice_font.setBold(True)
        self.notice_label.setFont(notice_font)
        self.notice_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum,
        )

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("overlay_details_tabs")
        self.tab_widget = self.tabs
        self.summary_tab = QWidget(self.tabs)
        self.summary_tab.setObjectName("overlay_summary_tab")
        self.summary_page = self.summary_tab
        self.selected_curves_tab = QWidget(self.tabs)
        self.selected_curves_tab.setObjectName("overlay_selected_curves_tab")
        self.selected_curves_page = self.selected_curves_tab

        self.summary_group = self._create_summary_group(self.summary_tab)
        summary_layout = QVBoxLayout(self.summary_tab)
        summary_layout.setContentsMargins(2, 2, 2, 2)
        summary_layout.addWidget(self.summary_group)
        summary_layout.addStretch(1)

        self.metrics_model = OverlayMetricsTableModel(parent=self)
        self.metrics_table = self._create_metrics_table(self.selected_curves_tab)
        selected_curves_layout = QVBoxLayout(self.selected_curves_tab)
        selected_curves_layout.setContentsMargins(4, 4, 4, 4)
        selected_curves_layout.addWidget(self.metrics_table)

        self.tabs.addTab(self.summary_tab, tr("Summary"))
        self.tabs.addTab(self.selected_curves_tab, tr("Selected Curves"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.notice_label)
        layout.addWidget(self.tabs, 1)
        self.clear()

    @property
    def current_plan(self) -> OverlayPlan | None:
        return self._current_plan

    @property
    def current_summary(self) -> OverlaySummary | None:
        return self._current_summary

    def clear(self) -> None:
        """Reset the presentation without affecting selection state elsewhere."""
        self._current_plan = None
        self._current_summary = None
        self.notice_label.clear()
        self.notice_label.hide()
        for label in self.summary_labels.values():
            label.setText("0")
        for key in ("best_pce", "mean_pce", "median_pce", "minimum_pce", "pce_range"):
            self.summary_labels[key].setText(format_pce(None))
        self.metrics_model.set_records(())

    def set_plan(self, plan: OverlayPlan) -> None:
        """Show a previously prepared overlay plan using its existing analysis records."""
        summary = build_overlay_summary(plan)
        self._current_plan = plan
        self._current_summary = summary

        count_values = {
            "selected": summary.selected_count,
            "valid": summary.valid_count,
            "warning": summary.warning_count,
            "invalid": summary.invalid_count,
            "previewed": summary.previewed_count,
        }
        for key, count in count_values.items():
            self.summary_labels[key].setText(str(count))

        pce_values = {
            "best_pce": summary.best_pce_percent,
            "mean_pce": summary.mean_pce_percent,
            "median_pce": summary.median_pce_percent,
            "minimum_pce": summary.minimum_pce_percent,
            "pce_range": summary.pce_range_percent,
        }
        for key, pce_value in pce_values.items():
            self.summary_labels[key].setText(format_pce(pce_value))

        self.notice_label.setText(
            tr("Previewing {preview} of {selected} selected curves.").format(
                preview=summary.previewed_count, selected=summary.selected_count
            )
            if summary.preview_limited
            else ""
        )
        self.notice_label.setVisible(summary.preview_limited)
        self.metrics_model.set_records(plan.selected_records)

    def _create_summary_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("Overlay summary"), parent)
        group.setObjectName("overlay_summary_group")
        layout = QGridLayout(group)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(2)
        fields = (
            (tr("Selected records"), "selected"),
            (tr("Valid curves"), "valid"),
            (tr("Warning curves"), "warning"),
            (tr("Invalid curves"), "invalid"),
            (tr("Previewed curves"), "previewed"),
            (tr("Best PCE"), "best_pce"),
            (tr("Mean PCE"), "mean_pce"),
            (tr("Median PCE"), "median_pce"),
            (tr("Minimum PCE"), "minimum_pce"),
            (tr("PCE range"), "pce_range"),
        )
        for index, (title, key) in enumerate(fields):
            row = index % 5
            column = (index // 5) * 2
            layout.addWidget(QLabel(f"{title}:", group), row, column)
            value = QLabel(group)
            value.setObjectName(f"overlay_summary_{key}")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.summary_labels[key] = value
            layout.addWidget(value, row, column + 1)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        return group

    def _create_metrics_table(self, parent: QWidget) -> QTableView:
        table = QTableView(parent)
        table.setObjectName("overlay_metrics_table")
        table.setModel(self.metrics_model)
        table.setAlternatingRowColors(True)
        table.setWordWrap(False)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(22)

        header = table.horizontalHeader()
        header.setSectionResizeMode(int(OverlayMetricColumn.FILE), QHeaderView.ResizeMode.Stretch)
        for column in (
            OverlayMetricColumn.VOC,
            OverlayMetricColumn.JSC,
            OverlayMetricColumn.FF,
            OverlayMetricColumn.PCE,
        ):
            header.setSectionResizeMode(int(column), QHeaderView.ResizeMode.ResizeToContents)
        return table
