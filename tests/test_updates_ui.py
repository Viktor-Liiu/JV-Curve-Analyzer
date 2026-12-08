"""Exercise the update UI without using GitHub, the Windows registry or an installed app."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMainWindow, QMessageBox

from jv_curve_analyzer.services.update_feed import Release, UpdateError
from jv_curve_analyzer.ui import updates

NEW = Release("1.1.0", "https://github.com/", "", 123, "a" * 64)


@pytest.fixture
def control(qtbot, monkeypatch, tmp_path):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(updates, "portable", lambda: True)
    win = QMainWindow()
    qtbot.addWidget(win)
    menu = win.menuBar().addMenu("Help")
    settings = QSettings(str(tmp_path / "update.ini"), QSettings.Format.IniFormat)
    controller = updates.UpdateController(win, menu, settings, lambda: False)
    controller.root = tmp_path
    win.show()
    yield controller
    controller.shutdown()


def test_silent_offline_check_is_async_and_coalesced(
    control, monkeypatch, qtbot
) -> None:  # type: ignore[no-untyped-def]
    calls: list[int] = []
    release = threading.Event()

    def blocked() -> None:
        calls.append(threading.get_ident())
        release.wait(5)
        raise UpdateError("Offline")

    monkeypatch.setattr(updates.update_feed, "check_for_update", blocked)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: pytest.fail("unexpected modal"))
    control._automatic_check()
    qtbot.waitUntil(lambda: bool(calls))
    assert calls[0] != threading.get_ident()
    assert not control.check_action.isEnabled()
    control.check()
    release.set()
    qtbot.waitUntil(lambda: not control.phase)
    assert len(calls) == 1
    assert not control.settings.contains(updates.LAST)
    assert control.check_action.isEnabled()


def test_persisted_opt_out_cooldown_and_manual_check(
    control, monkeypatch, qtbot
) -> None:  # type: ignore[no-untyped-def]
    seen: list[str] = []
    monkeypatch.setattr(updates.update_feed, "check_for_update", lambda: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: seen.append(a[2]))
    control.settings.setValue(updates.LAST, int(time.time()))
    control._automatic_check()
    assert not control.phase
    control.automatic.setChecked(False)
    assert control.settings.value(updates.AUTO) is False
    control.settings.setValue(updates.LAST, 0)
    control._automatic_check()
    assert not control.phase
    control.check_action.trigger()
    qtbot.waitUntil(lambda: bool(seen))
    assert "up to date" in seen[0]
    assert int(control.settings.value(updates.LAST)) > 0


def test_update_requires_confirmation(control, monkeypatch, qtbot) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(updates.update_feed, "check_for_update", lambda: NEW)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    monkeypatch.setattr(updates, "_prepare", lambda *_: pytest.fail("unconfirmed download"))
    control.check()
    qtbot.waitUntil(lambda: not control.phase)
    assert control.window.isVisible()


def test_confirmed_update_closes_only_after_helper_is_ready(
    control, monkeypatch, qtbot, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    threads: list[int] = []
    staged = tmp_path / "staged"
    gate = threading.Event()

    def launch(path: Path, root: Path) -> None:
        assert (path, root) == (staged, tmp_path)
        threads.append(threading.get_ident())
        gate.wait(5)

    monkeypatch.setattr(updates.update_feed, "check_for_update", lambda: NEW)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(updates, "_prepare", lambda *_: staged)
    monkeypatch.setattr(updates.update_install, "launch_update", launch)
    control.check()
    qtbot.waitUntil(lambda: bool(threads))
    assert control.window.isVisible() and threads[0] != threading.get_ident()
    gate.set()
    qtbot.waitUntil(lambda: not control.window.isVisible())


def test_shutting_down_during_download_suppresses_restart(
    control, monkeypatch, qtbot, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    gate = threading.Event()
    discarded: list[Path] = []
    monkeypatch.setattr(updates.update_feed, "check_for_update", lambda: NEW)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(updates, "_prepare", lambda *_: (gate.wait(5), tmp_path)[1])
    monkeypatch.setattr(updates.update_install, "discard_update", discarded.append)
    monkeypatch.setattr(
        updates.update_install, "launch_update", lambda *_: pytest.fail("unexpected restart")
    )
    control.check()
    qtbot.waitUntil(lambda: control.phase == "download")
    control.shutdown()
    gate.set()
    qtbot.waitUntil(lambda: bool(discarded))
    assert discarded == [tmp_path]


def test_user_sees_manual_failure_and_can_retry(
    control, monkeypatch, qtbot
) -> None:  # type: ignore[no-untyped-def]
    messages: list[str] = []

    def fail() -> None:
        raise UpdateError("Checksum unavailable")

    monkeypatch.setattr(updates.update_feed, "check_for_update", fail)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: messages.append(a[2]))
    control.check()
    qtbot.waitUntil(lambda: bool(messages))
    assert messages == ["Checksum unavailable"]
    assert control.check_action.isEnabled()


def test_offer_includes_versions_and_notes(control, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from dataclasses import replace

    seen: list[str] = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: seen.append(a[2]))
    control._offer(replace(NEW, notes="More reliable exports."))
    assert NEW.version in seen[0] and updates.__version__ in seen[0]
    assert "More reliable exports." in seen[0]


def test_only_acknowledge_visible_window(qtbot) -> None:  # type: ignore[no-untyped-def]
    from jv_curve_analyzer.app import _acknowledge_visible_window

    win = QMainWindow()
    qtbot.addWidget(win)
    calls: list[bool] = []
    _acknowledge_visible_window(win, lambda: calls.append(win.isVisible()))
    qtbot.wait(220)
    assert calls == []
    win.show()
    qtbot.waitUntil(lambda: bool(calls))
    assert calls == [True]


def test_opt_in_ini_persists_settings_without_registry_fallback(tmp_path: Path) -> None:
    from jv_curve_analyzer.app import _portable_settings
    from jv_curve_analyzer.services.settings_service import SettingsService

    path = tmp_path / "JV Curve Analyzer.portable.ini"
    assert _portable_settings(tmp_path) is None
    path.touch()
    ini = _portable_settings(tmp_path)
    assert ini is not None and not ini.fallbacksEnabled()
    assert Path(ini.fileName()) == path
    settings = SettingsService(ini)
    settings.set_quick_access_custom_paths([tmp_path])
    ini.setValue(updates.AUTO, False)
    ini.sync()
    reopened = _portable_settings(tmp_path)
    assert reopened is not None
    assert SettingsService(reopened).quick_access_custom_paths() == (tmp_path,)
    assert not reopened.value(updates.AUTO, True, type=bool)


def test_portable_settings_reject_links_and_directories(tmp_path: Path) -> None:
    from jv_curve_analyzer.app import _portable_settings

    path = tmp_path / "JV Curve Analyzer.portable.ini"
    path.mkdir()
    with pytest.raises(OSError, match="regular"):
        _portable_settings(tmp_path)
    path.rmdir()
    other = tmp_path / "unrelated.ini"
    other.write_text("private")
    path.hardlink_to(other)
    with pytest.raises(OSError, match="regular"):
        _portable_settings(tmp_path)
    assert other.read_text() == "private"
