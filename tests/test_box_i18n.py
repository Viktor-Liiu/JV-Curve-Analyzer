"""Translated box plot controls must leave project data and exported identifiers intact."""

import csv
import io
import json
from collections import Counter
from pathlib import Path
from string import Formatter

import pytest
from PySide6.QtCore import QSettings

from jv_curve_analyzer import i18n
from jv_curve_analyzer.core.box import STATS_HEADERS, summarize
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.box_plot import Distribution
from jv_curve_analyzer.services.analysis_service import AnalysisService
from jv_curve_analyzer.translations.box import MESSAGES
from jv_curve_analyzer.ui.box_canvas import _sample, _summary
from jv_curve_analyzer.ui.box_settings import (
    _BUILTINS,
    _CHOICES,
    _TEMPLATE_KEY,
    BoxSettingsDialog,
)
from jv_curve_analyzer.ui.box_window import BoxWindow


def test_box_catalog_preserves_placeholders_and_settings_metadata():
    def fields(message):
        return Counter(name for _, name, _, _ in Formatter().parse(message) if name is not None)

    for source, texts in MESSAGES.items():
        assert len(texts) == len(i18n.LANGUAGES) - 1
        for text in texts:
            assert text.strip() and fields(source) == fields(text), (source, text)
    assert set(_BUILTINS) <= MESSAGES.keys()
    assert set(_CHOICES.values()) <= MESSAGES.keys()
    assert set(STATS_HEADERS) - {"N"} <= MESSAGES.keys()


@pytest.mark.parametrize(
    ("language", "statistics", "mean"),
    [
        ("en", "Statistics", "Mean"),
        ("zh_CN", "统计结果", "均值"),
        ("zh_TW", "統計結果", "平均值"),
        ("ru", "Статистика", "Среднее"),
        ("ja", "統計", "平均値"),
    ],
)
def test_box_interface_keeps_user_text_and_export_keys(
    qtbot, monkeypatch, tmp_path, language, statistics, mean
):
    monkeypatch.setattr(i18n, "_language", language)
    settings = QSettings(str(tmp_path / "isolated.ini"), QSettings.Format.IniFormat)
    settings.setValue(_TEMPLATE_KEY, json.dumps({"Mean": {"whisker": "se"}}))
    window = BoxWindow(settings, 0.049)
    qtbot.addWidget(window)
    window.project_path = tmp_path / "Statistics.jvbox"
    window._update_title()
    assert window.windowTitle().startswith("Statistics.jvbox")
    assert window.tabs.tabText(1) == statistics
    assert window.panel.search.placeholderText() == tr("Filter by file, folder, group or status")
    assert window.panel.up.toolTip() == tr("Move group up")
    assert window.canvas.canvas.accessibleName() == tr("Photovoltaic parameter distributions")

    path = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"
    records = AnalysisService().analyze_paths([path], pixel_area_cm2=0.049)
    window.project.add(records)
    window.project.create_group("Mean", "#327799")
    window.project.assign([path], "Mean")
    window.panel.refresh()
    row = window.panel.files.topLevelItem(0)
    assert row.text(1) == "Mean"
    status = tr(records[0].status.value.title())
    assert row.text(2) == status
    assert f"Mean · {status}" in _sample(records[0], "Mean", False)
    group = Distribution("Mean", "#327799", 1, summarize([1.0, 2.0]), ())
    tip = _summary(group, "ff", False)
    assert tip.startswith("Mean · FF") and f"{mean} 1.5" in tip
    window.options.update(whisker="sd", ff_percent=False)
    window.populate_stats()
    assert window.stats.horizontalHeaderItem(4).text() == mean
    assert window.stats.item(0, 0).text() == "Mean"
    assert window.stats.item(2, 2).text() == tr("fraction")
    assert window.stats.item(2, 13).text() == tr("Mean ± SD")
    payload = window.project.csv_bytes(window.options, raw=False).decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(payload)))
    assert rows[0] == list(STATS_HEADERS)
    assert rows[3][:3] == ["Mean", "FF", "fraction"]
    assert rows[3][13] == "sd"

    editor = BoxSettingsDialog(window.options, settings)
    qtbot.addWidget(editor)
    assert editor.tabs.tabText(0) == tr("Axes")
    templates = editor.templates
    assert templates.itemText(templates.findData("Publication")) == tr("Publication")
    templates.setCurrentIndex(templates.findData("Mean"))
    assert templates.currentText() == "Mean"
    editor.load_button.click()
    assert editor.controls["whisker"].currentText() == tr("Mean ± SE")
    assert editor.style_values()["whisker"] == "se"
