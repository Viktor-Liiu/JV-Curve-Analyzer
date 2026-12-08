"""Language persistence and contracts shared by all localized workspaces."""

import ast
from pathlib import Path
from string import Formatter

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QFileDialog, QMessageBox

from jv_curve_analyzer import i18n
from jv_curve_analyzer.app import _portable_settings
from jv_curve_analyzer.services.plot_export import PlotExportFormat
from jv_curve_analyzer.translations import about, application, box, measurements
from jv_curve_analyzer.ui.dialogs.plot_export_dialog import choose_plot_export_target
from jv_curve_analyzer.ui.main_window import MainWindow


def test_catalog_contract() -> None:
    def fields(text: str) -> list[tuple[str, str | None, str | None]]:
        return sorted(
            (field, spec, conversion)
            for _, field, spec, conversion in Formatter().parse(text)
            if field is not None
        )

    catalog: dict[str, tuple[str, str, str, str]] = {}
    for module in (application, measurements, box, about):
        for key, values in module.MESSAGES.items():
            assert len(values) == len(i18n.LANGUAGES) - 1
            assert catalog.setdefault(key, values) == values, key
            for value in values:
                assert value.strip() and fields(value) == fields(key), (key, value)
    for source in Path(i18n.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"tr", "translate_for"}
                and node.args
                and isinstance(node.args[-1], ast.Constant)
            ):
                assert node.args[-1].value in catalog, (source, node.lineno, node.args[-1].value)


def test_english_fallback(tmp_path, monkeypatch):
    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setenv("LANG", "ja_JP")
    assert i18n.preferred_language(settings) == "en"
    settings.setValue(i18n.LANGUAGE_KEY, "unknown")
    assert i18n.preferred_language(settings) == "en"
    assert i18n.translate_for("ru", "unmapped technical error") == "unmapped technical error"


@pytest.mark.parametrize(
    ("code", "refresh", "cancel"),
    [
        ("en", "Refresh", "Cancel"),
        ("zh_CN", "刷新", "取消"),
        ("zh_TW", "重新整理", "取消"),
        ("ru", "Обновить", "Отмена"),
        ("ja", "更新", "キャンセル"),
    ],
)
def test_language_menu_and_next_portable_start(
    qtbot, qapp, tmp_path, monkeypatch, code, refresh, cancel
):
    (tmp_path / "JV Curve Analyzer.portable.ini").touch()
    settings = _portable_settings(tmp_path)
    assert settings is not None
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    notices = []
    monkeypatch.setattr(QMessageBox, "information", lambda _, title, body: notices.append(body))
    actions = {action.data(): action for action in window.language_menu.actions()}
    assert [item.text() for item in actions.values()] == list(i18n.LANGUAGES.values())
    actions[code].trigger()
    assert [key for key, item in actions.items() if item.isChecked()] == [code]
    assert window.toolbar.refresh_action.text() == "Refresh"
    assert bool(notices) == (code != "en")
    settings = _portable_settings(tmp_path)
    assert settings is not None
    assert i18n.preferred_language(settings) == code
    try:
        i18n.install_language(qapp, i18n.preferred_language(settings))
        reopened = MainWindow(settings=settings)
        qtbot.addWidget(reopened)
        assert reopened.toolbar.refresh_action.text() == refresh
        assert qapp.translate("QPlatformTheme", "Cancel") == cancel
        assert reopened.box_action.text() == i18n.tr("Box Plot Analyzer")
        assert reopened.language_menu.title() == i18n.tr("&Language")
        if notices:
            assert notices == [i18n.tr("Restart the application to apply the language change.")]
    finally:
        i18n.install_language(qapp, "en")


def test_translated_save_filters_keep_format(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(i18n, "_language", "ja")

    def choose(parent, caption, name, filters, selected, options):
        assert caption == "現在のグラフを出力"
        assert selected == "PNG 画像 (*.png)"
        return str(tmp_path / "my chart"), filters.split(";;")[1]

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)
    target = choose_plot_export_target(None, tmp_path / "my chart")
    assert target is not None and target.target.suffix == PlotExportFormat.SVG.suffix
