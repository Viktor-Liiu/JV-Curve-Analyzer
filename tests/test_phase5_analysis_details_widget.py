from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QPlainTextEdit, QSizePolicy, QStackedWidget, QTabWidget

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.formatting import MISSING_VALUE
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.ui.analysis_details_widget import AnalysisDetailsWidget

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_details_widget_starts_in_clear_empty_state(qtbot) -> None:
    widget = AnalysisDetailsWidget()
    qtbot.addWidget(widget)

    assert widget.current_record is None
    assert widget.empty_label.text() == "No analysis record selected."
    assert widget.pages.currentWidget() is widget.empty_page
    assert widget.findChild(QStackedWidget, "analysis_details_pages") is widget.pages


def test_details_widget_formats_reference_metrics_and_qc(qtbot) -> None:
    widget = AnalysisDetailsWidget()
    qtbot.addWidget(widget)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049, root_folder=FIXTURE.parent)

    widget.set_record(record)

    assert widget.current_record is record
    assert widget.pages.currentWidget() is widget.record_page
    assert widget.filename_label.text() == "Synthetic Cell 1.csv"
    assert widget.path_label.text() == str(FIXTURE.resolve())
    assert widget.analysis_status_label.text() == "Warning"
    assert widget.value_labels["voc"].text() == "0.7869 V"
    assert widget.value_labels["jsc"].text() == "32.98 mA cm⁻²"
    assert widget.value_labels["vmpp"].text() == "0.6565 V"
    assert widget.value_labels["jmpp"].text() == "30.79 mA cm⁻²"
    assert widget.value_labels["pmax"].text() == "20.22 mW cm⁻²"
    assert widget.value_labels["pce"].text() == "20.22%"
    assert widget.value_labels["ff"].text() == "0.7790"
    assert widget.area_label.text() == "0.049 cm²"
    assert widget.point_count_label.text() == "91"
    assert widget.scan_direction_label.text() == "Reverse"
    assert widget.acquisition_order_label.text() == "DECREASING"
    assert widget.qc_status_label.text() == "Valid With Warnings"
    assert widget.qc_score_label.text() == "100 / 100"
    assert "QC_SUSTAINED_STEEP_SLOPE" in widget.qc_issues_text.toPlainText()
    assert "sustained steep region" in widget.qc_issues_text.toPlainText().lower()
    assert "Warning" in widget.record_messages_text.toPlainText()
    assert widget.state_label.isHidden()


def test_details_widget_keeps_invalid_file_provenance_and_errors_visible(qtbot) -> None:
    widget = AnalysisDetailsWidget()
    qtbot.addWidget(widget)
    record = AnalysisRecord(
        absolute_path=Path("C:/measurements/broken.csv"),
        relative_path=Path("broken.csv"),
        display_name="broken.csv",
        pixel_area_cm2=0.049,
        status=AnalysisStatus.INVALID,
        warnings=("One row was omitted.",),
        errors=("Required column 'V (V)' is missing.",),
    )

    widget.set_record(record)

    assert widget.current_record is record
    assert widget.filename_label.text() == "broken.csv"
    assert widget.analysis_status_label.text() == "Invalid"
    assert widget.state_label.text() == "Analysis unavailable for this file."
    assert not widget.state_label.isHidden()
    assert widget.value_labels["voc"].text() == MISSING_VALUE
    assert widget.value_labels["pce"].text() == MISSING_VALUE
    assert widget.point_count_label.text() == "0"
    assert widget.qc_status_label.text() == "Unavailable"
    assert widget.qc_score_label.text() == MISSING_VALUE
    assert widget.qc_issues_text.toPlainText() == "No QC issues reported."
    messages = widget.record_messages_text.toPlainText()
    assert "Warning — One row was omitted." in messages
    assert "Error — Required column 'V (V)' is missing." in messages


def test_details_widget_can_clear_a_previous_record(qtbot) -> None:
    widget = AnalysisDetailsWidget()
    qtbot.addWidget(widget)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    widget.set_record(record)

    widget.set_record(None)

    assert widget.current_record is None
    assert widget.pages.currentWidget() is widget.empty_page
    assert widget.empty_label.text() == "No analysis record selected."


def test_details_widget_uses_persistent_category_tabs(qtbot) -> None:
    widget = AnalysisDetailsWidget()
    qtbot.addWidget(widget)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)

    assert widget.category_tabs is widget.tabs
    assert widget.tab_widget is widget.tabs
    assert widget.findChild(QTabWidget, "analysis_details_tabs") is widget.tabs
    assert [widget.tabs.tabText(index) for index in range(widget.tabs.count())] == [
        "Metrics",
        "Measurement",
        "Warnings",
    ]
    assert widget.tabs.widget(0) is widget.metrics_tab
    assert widget.tabs.widget(1) is widget.measurement_tab
    assert widget.tabs.widget(2) is widget.warnings_tab
    assert widget.metrics_group.objectName() == "analysis_details_metrics_group"
    assert widget.context_group.objectName() == "analysis_details_context_group"
    assert widget.quality_group.objectName() == "analysis_details_quality_group"

    widget.set_record(record)
    widget.tabs.setCurrentWidget(widget.warnings_tab)
    widget.show()
    qtbot.wait(10)

    assert widget.warnings_tab.isVisibleTo(widget)
    assert not widget.metrics_tab.isVisibleTo(widget)
    assert not widget.measurement_tab.isVisibleTo(widget)

    widget.show_empty()
    widget.set_record(record)

    assert widget.tabs.currentWidget() is widget.warnings_tab


def test_warning_editors_keep_a_real_size_hint_and_scroll_long_content(qtbot) -> None:
    widget = AnalysisDetailsWidget()
    qtbot.addWidget(widget)
    record = AnalysisRecord(
        absolute_path=Path("C:/measurements/many-warnings.csv"),
        relative_path=Path("many-warnings.csv"),
        display_name="many-warnings.csv",
        pixel_area_cm2=0.049,
        status=AnalysisStatus.WARNING,
        warnings=tuple(f"Detailed warning line {index}." for index in range(100)),
    )

    widget.set_record(record)
    widget.tabs.setCurrentWidget(widget.warnings_tab)
    widget.resize(480, 220)
    widget.show()
    qtbot.wait(10)

    assert isinstance(widget.qc_issues_text, QPlainTextEdit)
    assert isinstance(widget.record_messages_text, QPlainTextEdit)
    assert widget.tabs.sizePolicy().verticalPolicy() is QSizePolicy.Policy.Preferred
    assert widget.qc_issues_text.minimumHeight() > 0
    assert widget.record_messages_text.minimumHeight() > 0
    assert widget.record_messages_text.verticalScrollBar().maximum() > 0
    assert widget.record_page.minimumSizeHint().height() >= widget.tabs.minimumSizeHint().height()
