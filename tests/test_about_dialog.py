from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox
from pytestqt.qtbot import QtBot

import jv_curve_analyzer.ui.dialogs.about_dialog as about_dialog_module
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services.settings_service import PIXEL_AREA_KEY
from jv_curve_analyzer.ui.dialogs.about_dialog import (
    ABOUT_MINIMUM_SIZE,
    ABOUT_PREFERRED_SIZE,
    AUTHOR_AVATAR_SIZE,
    AboutDialog,
    render_circular_portrait,
    runtime_versions,
)
from jv_curve_analyzer.ui.main_window import MainWindow
from jv_curve_analyzer.version import (
    APPLICATION_MODE,
    AUTHOR_NAME,
    GITHUB_PROFILE_URL,
    GITHUB_USERNAME,
    RELEASE_CHANNEL,
    __release_date__,
    __version__,
)


def test_about_dialog_has_analyzer_identity_badges_author_and_capabilities(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog()
    qtbot.addWidget(dialog)

    assert dialog.windowTitle() == "About J-V Curve Analyzer"
    assert not dialog.windowIcon().isNull()
    assert dialog.title_label.text() == "J-V Curve Analyzer"
    assert dialog.subtitle_label.text() == "Batch photovoltaic current-voltage analysis"
    assert dialog.version_label.text() == f"Version {__version__}"
    assert dialog.channel_badge.text() == RELEASE_CHANNEL == "Stable Release"
    assert dialog.mode_badge.text() == APPLICATION_MODE == "Offline-first desktop application"
    assert dialog.portrait_source == "packaged local GitHub avatar"
    assert dialog.author_portrait_label.pixmap() is not None
    assert not dialog.author_portrait_label.pixmap().isNull()
    assert (
        dialog.author_portrait_label.pixmap().deviceIndependentSize().toSize() == AUTHOR_AVATAR_SIZE
    )
    assert dialog.author_label.text() == AUTHOR_NAME == "Xuanyu (Viktor) Liu"
    assert GITHUB_USERNAME in dialog.github_link_label.text()
    assert GITHUB_PROFILE_URL in dialog.github_link_label.text()
    assert dialog.author_profile_button.text() == "Open GitHub Profile"

    assert tuple(dialog.capability_cards) == (
        "Batch Folder Analysis",
        "J-V Metrics and Quality Control",
        "Curve Preview and Comparison",
        "Reproducible Export",
    )
    assert (
        "axis limits" in dialog.capability_description_labels["Curve Preview and Comparison"].text()
    )
    assert "PNG/SVG" in dialog.capability_description_labels["Reproducible Export"].text()


@pytest.mark.parametrize("language", ["zh_CN", "zh_TW", "ru", "ja"])
def test_about_localizes_presented_text_but_preserves_diagnostics(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, language: str
) -> None:
    settings = QSettings(str(tmp_path / "private.ini"), QSettings.Format.IniFormat)
    log = tmp_path / "private.log"
    english = AboutDialog(settings=settings, log_path=log)
    qtbot.addWidget(english)
    monkeypatch.setattr("jv_curve_analyzer.i18n._language", language)
    dialog = AboutDialog(settings=settings, log_path=log)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.technical_details_button.click()
    for source, localized in [
        (english.windowTitle(), dialog.windowTitle()),
        (english.subtitle_label.text(), dialog.subtitle_label.text()),
        (english.description_label.text(), dialog.description_label.text()),
        (english.attribution_label.text(), dialog.attribution_label.text()),
        (english.footer_label.text(), dialog.footer_label.text()),
        (english.channel_badge.text(), dialog.channel_badge.text()),
        (english.mode_badge.text(), dialog.mode_badge.text()),
        (english.release_date_label.text(), dialog.release_date_label.text()),
        (english.technical_details_button.text(), dialog.technical_details_button.text()),
        (english.copy_system_info_button.text(), dialog.copy_system_info_button.text()),
        (english.close_button.text(), dialog.close_button.text()),
    ]:
        assert localized and localized != source
    for title, description in about_dialog_module._CAPABILITIES:
        assert dialog.capability_description_labels[title].text() == tr(description) != description
        labels = dialog.capability_cards[title].findChildren(QLabel)
        assert tr(title) != title and tr(title) in [item.text() for item in labels]
    assert dialog.technical_detail_labels["Log path"].text() == str(log)
    assert dialog.system_info_labels["Version"].text() == __version__
    assert dialog.system_info_labels["Author"].text() == AUTHOR_NAME
    assert "V (V)" in dialog.system_info_labels["Measurement profile"].text()
    dialog.copy_system_info()
    assert dialog.copy_status_label.text() == tr("System information copied")
    assert (
        QApplication.clipboard().text() == english.diagnostics_text() == dialog.diagnostics_text()
    )
    assert str(tmp_path) not in dialog.diagnostics_text()


@pytest.mark.parametrize(
    ("width", "expected_mode"),
    ((1060, "wide"), (720, "compact"), (600, "compact"), (376, "narrow")),
)
def test_about_header_badges_remain_practically_visible_during_reflow(
    qtbot,
    width: int,
    expected_mode: str,
) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog()
    qtbot.addWidget(dialog)
    dialog.setMinimumSize(QSize(1, 1))
    dialog.resize(width, 700)
    dialog.show()
    qtbot.wait(10)

    assert dialog._responsive_layout_mode == expected_mode
    for badge in dialog.badges:
        assert badge.isVisibleTo(dialog)
        assert badge.width() >= badge.minimumWidth() >= 96
        assert badge.height() >= badge.minimumHeight() > 0
    assert not [badge for badge in dialog.badges if badge.width() <= 12]


def test_about_uses_initials_only_when_packaged_avatar_loading_fails(
    qtbot,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(about_dialog_module, "load_author_avatar", QImage)
    dialog = AboutDialog()
    qtbot.addWidget(dialog)

    assert dialog.portrait_source == "initials fallback"
    assert dialog.author_portrait_label.pixmap() is not None
    assert not dialog.author_portrait_label.pixmap().isNull()
    assert dialog.author_portrait_label.property("portraitSource") == "initials fallback"
    assert dialog.author_portrait_label.accessibleDescription().endswith("initials fallback")


def test_circular_avatar_rendering_is_center_cropped_and_dpi_aware() -> None:
    source = QImage(240, 120, QImage.Format.Format_RGB32)
    source.fill(QColor("#cc5500"))

    pixmap = render_circular_portrait(
        source,
        AUTHOR_AVATAR_SIZE,
        device_pixel_ratio=2.0,
    )
    rendered = pixmap.toImage()

    assert pixmap.devicePixelRatio() == 2.0
    assert pixmap.deviceIndependentSize().toSize() == AUTHOR_AVATAR_SIZE
    assert rendered.size() == QSize(208, 208)
    assert rendered.hasAlphaChannel()
    assert rendered.pixelColor(0, 0).alpha() == 0
    assert rendered.pixelColor(104, 104).alpha() == 255


def test_about_opening_performs_no_profile_or_avatar_network_action(qtbot) -> None:  # type: ignore[no-untyped-def]
    opened_urls: list[str] = []
    dialog = AboutDialog(url_opener=lambda url: opened_urls.append(url.toString()) is not None)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.wait(10)

    assert opened_urls == []
    assert dialog.portrait_source == "packaged local GitHub avatar"


def test_about_dialog_has_structured_system_information_and_standalone_attribution(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog(current_pixel_area_cm2=0.075)
    qtbot.addWidget(dialog)

    required_fields = {
        "Version",
        "Release channel",
        "Release date",
        "Author",
        "Python",
        "PySide6",
        "Qt",
        "Platform",
        "Current pixel area",
        "Default pixel area",
        "Application mode",
        "Measurement profile",
        "Settings path",
        "Log path",
    }
    assert required_fields <= dialog.system_info_labels.keys()
    assert dialog.system_info_labels["Release date"].text() == __release_date__
    assert dialog.system_info_labels["Default pixel area"].text() == "0.049 cm²"
    assert dialog.system_info_labels["Current pixel area"].text() == "0.075 cm²"
    assert "V (V), I (A)" in dialog.system_info_labels["Measurement profile"].text()
    assert "voltage inverted" in dialog.system_info_labels["Measurement profile"].text()
    assert "current normal" in dialog.system_info_labels["Measurement profile"].text()

    attribution = dialog.attribution_label.text()
    assert "standalone application" in attribution
    assert "Perovskite Lab Tracker" in attribution
    assert "not a runtime dependency" in attribution
    assert dialog.profile_value_labels["View"].text() == "Processed view only"


def test_about_dialog_reports_all_runtime_versions(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog()
    qtbot.addWidget(dialog)

    versions = dict(runtime_versions())
    assert set(versions) == {"Python", "Qt", "PySide6", "Matplotlib", "NumPy", "pandas"}
    assert all(value and value != "Not available" for value in versions.values())
    assert {
        component: label.text() for component, label in dialog.runtime_version_labels.items()
    } == versions


def test_about_dialog_is_scroll_safe_and_actions_remain_outside_scroll_area(qtbot) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog()
    qtbot.addWidget(dialog)

    assert ABOUT_PREFERRED_SIZE == QSize(1060, 780)
    assert ABOUT_MINIMUM_SIZE == QSize(720, 520)
    screen = dialog.screen()
    assert screen is not None
    available = screen.availableGeometry()
    assert dialog.minimumWidth() == min(720, max(1, int(available.width() * 0.94)))
    assert dialog.minimumHeight() == min(520, max(1, int(available.height() * 0.92)))
    assert available.contains(dialog.geometry())
    assert dialog.scroll_area.widgetResizable()
    assert dialog.scroll_area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert dialog.scroll_area.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    dialog.resize(ABOUT_MINIMUM_SIZE)
    dialog.show()
    qtbot.wait(10)
    assert dialog.scroll_area.horizontalScrollBar().maximum() == 0
    assert dialog.scroll_area.verticalScrollBar().maximum() > 0
    version_position = dialog.system_information_layout.getItemPosition(
        dialog.system_information_layout.indexOf(dialog.system_info_labels["Version"])
    )
    channel_position = dialog.system_information_layout.getItemPosition(
        dialog.system_information_layout.indexOf(dialog.system_info_labels["Release channel"])
    )
    assert version_position[1] == 1
    assert channel_position[1] == 3
    for button in (
        dialog.github_profile_button,
        dialog.copy_system_info_button,
        dialog.close_button,
    ):
        assert not dialog.content_widget.isAncestorOf(button)
        assert button.isVisibleTo(dialog)
        assert dialog.rect().contains(button.mapTo(dialog, QPoint(0, 0)))
        assert dialog.rect().contains(button.mapTo(dialog, button.rect().bottomRight()))

    assert dialog.technical_details_widget.isHidden()
    assert not dialog.technical_details_button.isChecked()
    dialog.technical_details_button.click()
    assert not dialog.technical_details_widget.isHidden()
    assert dialog.technical_details_button.isChecked()


def test_about_dialog_reflows_without_hidden_horizontal_content_at_200_percent_size(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog()
    qtbot.addWidget(dialog)
    dialog.setMinimumSize(QSize(1, 1))
    dialog.resize(376, 368)
    dialog.show()
    qtbot.wait(10)

    assert dialog._responsive_layout_mode == "narrow"
    assert dialog.scroll_area.horizontalScrollBar().maximum() == 0
    assert dialog.content_widget.minimumSizeHint().width() <= dialog.scroll_area.viewport().width()
    assert dialog.button_box.orientation() == Qt.Orientation.Vertical

    dialog.technical_details_button.click()
    qtbot.wait(10)
    assert dialog.scroll_area.horizontalScrollBar().maximum() == 0
    assert dialog.close_button.isVisibleTo(dialog)


def test_about_dialog_reads_pixel_area_and_copies_complete_system_information(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    settings_path = tmp_path / "settings.ini"
    log_path = tmp_path / "jv_curve_analyzer.log"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    settings.setValue(PIXEL_AREA_KEY, 0.123456)
    dialog = AboutDialog(settings=settings, log_path=log_path)
    qtbot.addWidget(dialog)
    stored_settings_path = settings.fileName()

    assert dialog.system_info_labels["Current pixel area"].text() == "0.123456 cm²"
    assert dialog.technical_detail_labels["Settings path"].text() == stored_settings_path

    dialog.copy_system_info_button.click()
    copied = QApplication.clipboard().text()
    for field in (
        "J-V Curve Analyzer system information",
        "Application name: J-V Curve Analyzer",
        f"Application version: {__version__}",
        f"Release date: {__release_date__}",
        f"Release channel: {RELEASE_CHANNEL}",
        f"Author: {AUTHOR_NAME}",
        f"GitHub profile: {GITHUB_PROFILE_URL}",
        "Python:",
        "Qt:",
        "PySide6:",
        "Matplotlib:",
        "NumPy:",
        "pandas:",
        "Platform:",
        "Executable path:",
        "Settings path: [redacted; visible locally in About]",
        "Log path: [redacted; visible locally in About]",
        "Default pixel area: 0.049 cm²",
        "Current pixel area: 0.123456 cm²",
        "Measurement profile: V (V), I (A), voltage inverted, current normal",
        f"Application mode: {APPLICATION_MODE}",
    ):
        assert field in copied
    assert str(tmp_path) not in copied
    assert dialog.copy_status_label.text() == "System information copied"
    QApplication.clipboard().clear()


@pytest.mark.parametrize("clipboard_mode", ["unavailable", "raises", "rejects"])
def test_copy_system_info_reports_clipboard_failure_without_crashing(
    qtbot, monkeypatch, clipboard_mode: str
) -> None:  # type: ignore[no-untyped-def]
    dialog = AboutDialog()
    qtbot.addWidget(dialog)

    class FailedClipboard:
        def setText(self, _text: str) -> None:  # noqa: N802
            if clipboard_mode == "raises":
                raise RuntimeError("clipboard locked")

        def text(self) -> str:
            return "old clipboard content"

    monkeypatch.setattr(
        QApplication,
        "clipboard",
        lambda: None if clipboard_mode == "unavailable" else FailedClipboard(),
    )
    dialog.copy_system_info_button.click()
    assert dialog.copy_status_label.text() == "Could not copy system information. Try again."


def test_shareable_diagnostics_redacts_private_network_paths() -> None:
    text = about_dialog_module.diagnostics_text(
        settings_path=r"\\private-lab-server\restricted\user\settings.ini",
        log_path=r"\\private-lab-server\restricted\logs\session.log",
    )
    assert "private-lab-server" not in text
    assert "restricted" not in text
    assert "[redacted; visible locally in About]" in text


def test_about_dialog_opens_verified_github_profile(qtbot) -> None:  # type: ignore[no-untyped-def]
    opened_urls: list[str] = []

    def open_url(url) -> bool:  # type: ignore[no-untyped-def]
        opened_urls.append(url.toString())
        return True

    dialog = AboutDialog(url_opener=open_url)
    qtbot.addWidget(dialog)

    dialog.author_profile_button.click()
    dialog.github_profile_button.click()
    dialog.github_link_label.linkActivated.emit(GITHUB_PROFILE_URL)

    assert opened_urls == [GITHUB_PROFILE_URL, GITHUB_PROFILE_URL, GITHUB_PROFILE_URL]


def test_about_dialog_handles_github_open_failure_without_crashing(
    qtbot, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    warnings: list[tuple[str, str]] = []

    def record_warning(
        _parent, title: str, message: str
    ) -> QMessageBox.StandardButton:  # type: ignore[no-untyped-def]
        warnings.append((title, message))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "warning", record_warning)
    dialog = AboutDialog(url_opener=lambda _url: False)
    qtbot.addWidget(dialog)

    dialog.github_profile_button.click()

    assert warnings == [
        (
            "Could Not Open GitHub",
            "The GitHub profile could not be opened in the default browser.",
        )
    ]


def test_main_window_about_action_supplies_current_settings_and_pixel_area(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    opened: list[tuple[str, str, bool, str, str]] = []

    def record_exec(dialog: AboutDialog) -> int:
        opened.append(
            (
                dialog.objectName(),
                dialog.windowTitle(),
                dialog.windowIcon().isNull(),
                dialog.system_info_labels["Current pixel area"].text(),
                dialog.technical_detail_labels["Settings path"].text(),
            )
        )
        return 0

    settings_path = tmp_path / "main-window.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    stored_settings_path = settings.fileName()
    monkeypatch.setattr(AboutDialog, "exec", record_exec)
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    window.toolbar.pixel_area_spin.setValue(0.234567)

    window.about_action.trigger()

    assert opened == [
        (
            "about_dialog",
            "About J-V Curve Analyzer",
            False,
            "0.234567 cm²",
            stored_settings_path,
        )
    ]
