"""Box style controls, template persistence and project-input validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QInputDialog,
    QMessageBox,
    QScrollArea,
)
from pytestqt.qtbot import QtBot

from jv_curve_analyzer.core.box_style import METRICS, WHISKERS, normalize_style
from jv_curve_analyzer.ui.box_settings import (
    _TEMPLATE_KEY,
    BoxSettingsDialog,
    _ColorField,
)


@pytest.fixture
def settings(tmp_path: Path) -> QSettings:
    return QSettings(str(tmp_path / "box.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def dialog(qtbot: QtBot, settings: QSettings) -> BoxSettingsDialog:
    window = BoxSettingsDialog({}, settings)
    qtbot.addWidget(window)
    window.show()
    return window


def test_untrusted_project_inputs_are_filtered_without_affecting_other_metrics() -> None:
    style = normalize_style(
        {
            "axes": {
                "ff": {"min": 2, "max": 1, "title": "FF\nComparison"},
                "pce": {"min": 0, "max": 40, "tick": 2},
                "voc": {"tick": float("nan")},
                "jsc": ["incompatible"],
            },
            "whisker": "arbitrary",
            "ff_percent": "false",
            "extra": 1,
            "point_color": "url(secret)",
            "mean_marker": [],
            "grid_width": 10**500,
            "box_width": True,
            "font_family": "../../unknown",
            "aspect": 0.01,
            "text_color": "#A2c4FF",
            "main_title": "a" * 999,
            "point_alpha": float("inf"),
        }
    )
    assert style["whisker"] == "iqr" and style["ff_percent"] is True
    assert style["axes"]["ff"]["min"] is None
    assert style["axes"]["ff"]["title"] == "FFComparison"
    assert style["axes"]["pce"]["max"] == 40
    assert style["axes"]["voc"]["tick"] is None and "extra" not in style
    assert style["text_color"] == "#A2c4FF" and len(style["main_title"]) == 120
    default = normalize_style({})
    for key in (
        "point_color",
        "mean_marker",
        "grid_width",
        "box_width",
        "font_family",
        "aspect",
        "point_alpha",
    ):
        assert style[key] == default[key]
    assert normalize_style(style) == style
    assert normalize_style({"axes": False}) == default


def test_all_settings_have_editors_and_detached_defaults(dialog: BoxSettingsDialog) -> None:
    original = normalize_style({})
    assert dialog.style_values() == original
    assert set(dialog.controls) | {"axes", "ff_percent"} == set(original)
    assert set(dialog.axis_fields) == set(METRICS)
    assert dialog.templates.count() >= 5
    assert not dialog.delete_button.isEnabled()
    dialog.resize(515, 365)
    for i in range(dialog.tabs.count()):
        dialog.tabs.setCurrentIndex(i)
        assert isinstance(dialog.tabs.currentWidget(), QScrollArea)
    values = dialog.style_values()
    values["axes"]["ff"]["title"] = "Changed"
    assert dialog.style_values() == original
    assert all(normalize_style({"whisker": rule})["whisker"] == rule for rule in WHISKERS)


def test_manual_values_convert_only_ff_and_keep_full_precision(
    qtbot: QtBot, settings: QSettings
) -> None:
    style = normalize_style(
        {
            "axes": {
                "voc": {"min": -0.125, "max": 1.2, "tick": 0.2, "title": "Device A"},
                "ff": {"min": 18.325, "max": 90, "tick": 5, "minor": 4, "ylabel": "Quality"},
            },
            "jitter": 0.102357,
            "margin_top": 0.123456789,
        }
    )
    dialog = BoxSettingsDialog(style, settings)
    qtbot.addWidget(dialog)
    assert dialog.style_values() == style
    dialog.ff_units.setCurrentIndex(1)
    result = dialog.style_values()
    assert result["ff_percent"] is False
    assert result["axes"]["voc"] == style["axes"]["voc"]
    assert result["axes"]["ff"] == {**style["axes"]["ff"], "min": 0.18325, "max": 0.9, "tick": 0.05}
    for _ in range(4):
        dialog.ff_units.setCurrentIndex(0)
        dialog.ff_units.setCurrentIndex(1)
    dialog.ff_units.setCurrentIndex(0)
    assert dialog.style_values() == style
    assert dialog.axis_fields["ff"]["max"].text() == "90"
    dialog.axis_fields["ff"]["min"].clear()
    dialog.ff_units.setCurrentIndex(1)
    assert dialog.style_values()["axes"]["ff"]["min"] is None


@pytest.mark.parametrize(
    ("minimum", "maximum", "step"),
    [
        ("2", "1", ""),
        ("NaN", "1", ""),
        ("0", "inf", ""),
        ("0", "2", "-1"),
        ("0", "2", "0"),
        ("0", "2", "0.00001"),
        ("0", "value", ""),
        ("1e25", "", ""),
    ],
)
def test_reject_invalid_ranges_and_block_preview(
    dialog: BoxSettingsDialog, minimum: str, maximum: str, step: str
) -> None:
    fields = dialog.axis_fields["jsc"]
    for name, text in zip(("min", "max", "tick"), (minimum, maximum, step), strict=True):
        fields[name].setText(text)
    assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    assert not dialog.save_button.isEnabled()
    assert "Jsc" in dialog.status.text()
    dialog.accept()
    assert dialog.isVisible() and not dialog._preview.isActive()
    with pytest.raises(ValueError):
        dialog.style_values()
    for edit in fields.values():
        edit.clear()
    dialog.accept()
    assert dialog.result() == BoxSettingsDialog.DialogCode.Accepted


def test_bad_ff_text_does_not_partially_convert(dialog: BoxSettingsDialog) -> None:
    fields = dialog.axis_fields["ff"]
    fields["min"].setText("60")
    fields["max"].setText("oops")
    dialog.ff_units.setCurrentIndex(1)
    assert dialog.ff_units.currentIndex() == 0
    assert fields["min"].text() == "60" and fields["max"].text() == "oops"


def test_preview_debounce_and_cancel(dialog: BoxSettingsDialog, qtbot: QtBot) -> None:
    changes: list[dict[str, Any]] = []
    dialog.preview_changed.connect(changes.append)
    grid = dialog.controls["show_grid"]
    assert isinstance(grid, QCheckBox)
    grid.setChecked(False)
    dialog.axis_fields["pce"]["title"].setText("Batch 1")
    dialog.axis_fields["pce"]["title"].setText("Batch 2")
    qtbot.waitUntil(lambda: len(changes) > 0)
    assert len(changes) == 1 and not changes[0]["show_grid"]
    assert changes[0]["axes"]["pce"]["title"] == "Batch 2"
    grid.setChecked(True)
    dialog.reject()
    qtbot.wait(240)
    assert len(changes) == 1


def test_colors_and_transparency(
    dialog: BoxSettingsDialog, monkeypatch: pytest.MonkeyPatch
) -> None:
    color = dialog.controls["box_color"]
    assert isinstance(color, _ColorField)
    assert color.value() == "group" and not color.button.isEnabled()
    color.use_group.setChecked(False)
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_: QColor("#123456"))
    color.button.click()
    assert dialog.style_values()["box_color"] == "#123456"
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_: QColor())
    color.button.click()
    assert color.value() == "#123456"
    transparent = dialog.controls["transparent"]
    assert isinstance(transparent, QCheckBox)
    transparent.setChecked(True)
    assert not dialog.controls["background_color"].isEnabled()
    assert dialog.style_values()["transparent"]


def test_templates_round_trip_protect_presets_and_confirm_delete(
    dialog: BoxSettingsDialog, qtbot: QtBot, settings: QSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog.templates.setCurrentText("Publication")
    dialog.load_button.click()
    assert dialog.style_values()["show_panel_letters"]
    assert not dialog.delete_button.isEnabled()
    monkeypatch.setattr(QInputDialog, "getText", lambda *_: ("publication", True))
    dialog.save_button.click()
    assert not settings.contains(_TEMPLATE_KEY)
    dialog.axis_fields["pce"]["title"].setText("Luminous efficiency")
    monkeypatch.setattr(QInputDialog, "getText", lambda *_: ("Figure A / 批次 1", True))
    dialog.save_button.click()
    expected = dialog.style_values()
    assert dialog.delete_button.isEnabled()
    reopened = BoxSettingsDialog({}, QSettings(settings.fileName(), QSettings.Format.IniFormat))
    qtbot.addWidget(reopened)
    reopened.templates.setCurrentText("Figure A / 批次 1")
    reopened.load_button.click()
    assert reopened.style_values() == expected
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    reopened.delete_button.click()
    assert reopened.delete_button.isEnabled()
    reopened.axis_fields["pce"]["title"].setText("A different title")
    reopened.save_button.click()
    reopened.load_button.click()
    assert reopened.style_values() == expected
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    reopened.delete_button.click()
    assert reopened.templates.findText("Figure A / 批次 1") == -1
    assert json.loads(str(settings.value(_TEMPLATE_KEY))) == {}


def test_broken_template_library_does_not_block_editing(settings: QSettings, qtbot: QtBot) -> None:
    settings.setValue(_TEMPLATE_KEY, "invalid JSON")
    dialog = BoxSettingsDialog({}, settings)
    qtbot.addWidget(dialog)
    assert dialog.style_values() == normalize_style({})
    aspect = dialog.controls["aspect"]
    assert isinstance(aspect, QDoubleSpinBox)
    aspect.setValue(0.1)
    assert not dialog.save_button.isEnabled()
    aspect.setValue(1.75)
    assert dialog.style_values()["aspect"] == 1.75
