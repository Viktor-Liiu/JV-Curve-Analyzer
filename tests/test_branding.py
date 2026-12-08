from __future__ import annotations

import hashlib

from PySide6.QtCore import QSize

from jv_curve_analyzer.app import create_application
from jv_curve_analyzer.ui.branding import (
    APPLICATION_ICON_PATH,
    AUTHOR_AVATAR_PATH,
    WINDOWS_ICON_PATH,
    application_icon,
    load_author_avatar,
)
from jv_curve_analyzer.ui.main_window import MainWindow


def test_original_icon_resource_is_available() -> None:
    assert APPLICATION_ICON_PATH.is_file()
    assert APPLICATION_ICON_PATH.suffix == ".svg"
    assert "J-V Curve Analyzer application icon" in APPLICATION_ICON_PATH.read_text(
        encoding="utf-8"
    )
    assert not application_icon().isNull()


def test_generated_windows_icon_contains_multiple_resolutions() -> None:
    payload = WINDOWS_ICON_PATH.read_bytes()
    assert payload[:4] == b"\x00\x00\x01\x00"
    assert int.from_bytes(payload[4:6], "little") == 9


def test_verified_packaged_github_avatar_exists_decodes_and_has_no_metadata() -> None:
    payload = AUTHOR_AVATAR_PATH.read_bytes()
    avatar = load_author_avatar()

    assert AUTHOR_AVATAR_PATH.name == "viktor_github_avatar.png"
    assert payload.startswith(b"\x89PNG\r\n\x1a\n")
    assert hashlib.sha256(payload).hexdigest() == (
        "417ac4bfe1943c497f3048ebece371a8f7de0be0c6b44e7bd1d9cc97e521a247"
    )
    assert not avatar.isNull()
    assert avatar.size() == QSize(256, 256)
    assert b"eXIf" not in payload
    assert b"iTXt" not in payload
    assert b"tEXt" not in payload
    assert b"zTXt" not in payload
    assert b"avatars.githubusercontent.com" not in payload


def test_avatar_loading_is_independent_of_current_directory(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)

    assert not load_author_avatar().isNull()


def test_application_and_main_window_use_brand_icon(qtbot) -> None:  # type: ignore[no-untyped-def]
    app = create_application([])
    window = MainWindow()
    qtbot.addWidget(window)

    assert not app.windowIcon().isNull()
    assert not window.windowIcon().isNull()
