"""Reusable presentation of one analyzed J-V record and its quality report."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.formatting import (
    MISSING_VALUE,
    format_ff,
    format_jmpp,
    format_jsc,
    format_pce,
    format_pmax,
    format_vmpp,
    format_voc,
)
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.translations.measurements import localized_message


class AnalysisDetailsWidget(QWidget):
    """Show provenance, metrics, and QC evidence for a single analysis record."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("analysis_details_widget")
        self._current_record: AnalysisRecord | None = None
        self.value_labels: dict[str, QLabel] = {}

        self.pages = QStackedWidget(self)
        self.pages.setObjectName("analysis_details_pages")
        self.empty_page = self._create_empty_page()
        self.record_page = self._create_record_page()
        self.pages.addWidget(self.empty_page)
        self.pages.addWidget(self.record_page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)
        self.show_empty()

    @property
    def current_record(self) -> AnalysisRecord | None:
        """The record currently presented, if any."""
        return self._current_record

    def show_empty(self, message: str = "No analysis record selected.") -> None:
        """Clear any record and present a non-error empty state."""
        self._current_record = None
        self.empty_label.setText(tr(message))
        self.pages.setCurrentWidget(self.empty_page)

    def set_record(self, record: AnalysisRecord | None) -> None:
        """Present one record, or restore the empty state for ``None``."""
        if record is None:
            self.show_empty()
            return

        self._current_record = record
        self.filename_label.setText(record.display_name)
        self.filename_label.setToolTip(str(record.absolute_path))
        self.path_label.setText(str(record.absolute_path))
        self.path_label.setToolTip(str(record.absolute_path))
        self.analysis_status_label.setText(_analysis_status_text(record.status))

        self.value_labels["voc"].setText(format_voc(record.voc_v))
        self.value_labels["jsc"].setText(format_jsc(record.jsc_ma_cm2))
        self.value_labels["vmpp"].setText(format_vmpp(record.vmpp_v))
        self.value_labels["jmpp"].setText(format_jmpp(record.jmpp_ma_cm2))
        self.value_labels["pmax"].setText(format_pmax(record.pmax_mw_cm2))
        self.value_labels["pce"].setText(format_pce(record.pce_percent))
        self.value_labels["ff"].setText(format_ff(record.ff))

        self.area_label.setText(f"{record.pixel_area_cm2:.6g} cm²")
        self.point_count_label.setText(str(record.point_count))
        self.scan_direction_label.setText(
            _enum_label(record.semantic_scan_direction)
            if record.semantic_scan_direction
            else MISSING_VALUE
        )
        self.acquisition_order_label.setText(
            tr(record.scan_order) if record.scan_order else MISSING_VALUE
        )

        report = record.qc_report
        if report is None:
            self.qc_status_label.setText(tr("Unavailable"))
            self.qc_score_label.setText(MISSING_VALUE)
        else:
            self.qc_status_label.setText(_enum_label(report.status.value))
            self.qc_score_label.setText(f"{report.score} / 100")

        issue_lines = (
            tuple(f"{issue.code} — {localized_message(issue.message)}" for issue in report.issues)
            if report is not None
            else ()
        )
        self.qc_issues_text.setPlainText("\n".join(issue_lines) or tr("No QC issues reported."))
        self.record_messages_text.setPlainText(_record_messages(record))

        is_invalid = record.status is AnalysisStatus.INVALID
        self.state_label.setVisible(is_invalid)
        self.state_label.setText(tr("Analysis unavailable for this file.") if is_invalid else "")
        self.pages.setCurrentWidget(self.record_page)

    def _create_empty_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.empty_label = QLabel(page)
        self.empty_label.setObjectName("analysis_details_empty_label")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setStyleSheet("QLabel { color: palette(mid); padding: 16px; }")
        layout.addStretch()
        layout.addWidget(self.empty_label)
        layout.addStretch()
        return page

    def _create_record_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.filename_label = QLabel(page)
        self.filename_label.setObjectName("analysis_details_filename")
        font = self.filename_label.font()
        font.setBold(True)
        self.filename_label.setFont(font)
        self.filename_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.path_label = QLabel(page)
        self.path_label.setObjectName("analysis_details_path")
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setWordWrap(True)

        self.state_label = QLabel(page)
        self.state_label.setObjectName("analysis_details_invalid_state")
        self.state_label.setWordWrap(True)
        self.state_label.setStyleSheet("QLabel { color: palette(bright-text); font-weight: bold; }")

        layout.addWidget(self.filename_label)
        layout.addWidget(self.path_label)
        layout.addWidget(self.state_label)

        self.tabs = QTabWidget(page)
        self.tabs.setObjectName("analysis_details_tabs")
        self.tabs.setAccessibleName(tr("Analysis detail categories"))
        self.tabs.setDocumentMode(True)
        # The parent DetailPanel supplies an outer QScrollArea.  Keeping a real
        # vertical size hint here lets that viewport scroll when the main window
        # is short instead of crushing the tabs and their contents to zero.
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.category_tabs = self.tabs
        self.tab_widget = self.tabs

        self.metrics_tab = QWidget(self.tabs)
        self.metrics_tab.setObjectName("analysis_details_metrics_tab")
        self.metrics_page = self.metrics_tab
        metrics_layout = _tab_layout(self.metrics_tab)
        self.metrics_group = self._create_metrics_group(self.metrics_tab)
        metrics_layout.addWidget(self.metrics_group)
        metrics_layout.addStretch(1)

        self.measurement_tab = QWidget(self.tabs)
        self.measurement_tab.setObjectName("analysis_details_measurement_tab")
        self.measurement_page = self.measurement_tab
        measurement_layout = _tab_layout(self.measurement_tab)
        self.context_group = self._create_context_group(self.measurement_tab)
        measurement_layout.addWidget(self.context_group)
        measurement_layout.addStretch(1)

        self.warnings_tab = QWidget(self.tabs)
        self.warnings_tab.setObjectName("analysis_details_warnings_tab")
        self.warnings_page = self.warnings_tab
        warnings_layout = _tab_layout(self.warnings_tab)
        self.quality_group = self._create_quality_group(self.warnings_tab)
        warnings_layout.addWidget(self.quality_group)

        self.tabs.addTab(self.metrics_tab, tr("Metrics"))
        self.tabs.addTab(self.measurement_tab, tr("Measurement"))
        self.tabs.addTab(self.warnings_tab, tr("Warnings"))
        layout.addWidget(self.tabs, 1)
        return page

    def _create_metrics_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("Photovoltaic metrics"), parent)
        group.setObjectName("analysis_details_metrics_group")
        layout = QGridLayout(group)
        metric_rows = (
            ("Voc", "voc", "Jsc", "jsc"),
            ("Vmpp", "vmpp", "Jmpp", "jmpp"),
            ("Pmax", "pmax", "PCE", "pce"),
            ("FF", "ff", "", ""),
        )
        for row, (left_title, left_key, right_title, right_key) in enumerate(metric_rows):
            layout.addWidget(QLabel(f"{left_title}:", group), row, 0)
            left_value = _value_label(group, f"analysis_details_{left_key}")
            self.value_labels[left_key] = left_value
            layout.addWidget(left_value, row, 1)
            if right_key:
                layout.addWidget(QLabel(f"{right_title}:", group), row, 2)
                right_value = _value_label(group, f"analysis_details_{right_key}")
                self.value_labels[right_key] = right_value
                layout.addWidget(right_value, row, 3)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        return group

    def _create_context_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("Measurement"), parent)
        group.setObjectName("analysis_details_context_group")
        layout = QFormLayout(group)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.analysis_status_label = _value_label(group, "analysis_details_status")
        self.area_label = _value_label(group, "analysis_details_area")
        self.point_count_label = _value_label(group, "analysis_details_point_count")
        self.scan_direction_label = _value_label(group, "analysis_details_scan_direction")
        self.acquisition_order_label = _value_label(group, "analysis_details_scan_order")
        layout.addRow(tr("Analysis status:"), self.analysis_status_label)
        layout.addRow(tr("Pixel area:"), self.area_label)
        layout.addRow(tr("Processed points:"), self.point_count_label)
        layout.addRow(tr("Semantic scan direction:"), self.scan_direction_label)
        layout.addRow(tr("Acquisition order:"), self.acquisition_order_label)
        return group

    def _create_quality_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("Quality control"), parent)
        group.setObjectName("analysis_details_quality_group")
        layout = QGridLayout(group)

        self.qc_status_label = _value_label(group, "analysis_details_qc_status")
        self.qc_score_label = _value_label(group, "analysis_details_qc_score")
        layout.addWidget(QLabel(tr("QC status:"), group), 0, 0)
        layout.addWidget(self.qc_status_label, 0, 1)
        layout.addWidget(QLabel(tr("Score:"), group), 0, 2)
        layout.addWidget(self.qc_score_label, 0, 3)

        layout.addWidget(QLabel(tr("QC issues:"), group), 1, 0, 1, 4)
        self.qc_issues_text = _message_box(group, "analysis_details_qc_issues")
        layout.addWidget(self.qc_issues_text, 2, 0, 1, 4)

        layout.addWidget(QLabel(tr("Analysis warnings and errors:"), group), 3, 0, 1, 4)
        self.record_messages_text = _message_box(group, "analysis_details_record_messages")
        layout.addWidget(self.record_messages_text, 4, 0, 1, 4)
        layout.setColumnStretch(1, 1)
        layout.setColumnStretch(3, 1)
        layout.setRowStretch(2, 1)
        layout.setRowStretch(4, 1)
        return group


def _value_label(parent: QWidget, object_name: str) -> QLabel:
    label = QLabel(MISSING_VALUE, parent)
    label.setObjectName(object_name)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    return label


def _message_box(parent: QWidget, object_name: str) -> QPlainTextEdit:
    editor = QPlainTextEdit(parent)
    editor.setObjectName(object_name)
    editor.setReadOnly(True)
    editor.setMinimumHeight(48)
    editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
    return editor


def _tab_layout(tab: QWidget) -> QVBoxLayout:
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.setSpacing(0)
    return layout


def _analysis_status_text(status: AnalysisStatus) -> str:
    return _enum_label(status.value)


def _enum_label(value: str) -> str:
    return tr(value.replace("_", " ").title())


def _record_messages(record: AnalysisRecord) -> str:
    lines = tuple(
        tr("Warning — {message}").format(message=localized_message(message))
        for message in record.warnings
    ) + tuple(
        tr("Error — {message}").format(message=localized_message(message))
        for message in record.errors
    )
    return "\n".join(lines) or tr("No analysis warnings or errors.")
