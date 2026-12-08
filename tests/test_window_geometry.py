from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QSettings, QSize
from PySide6.QtWidgets import QApplication, QDialog

from jv_curve_analyzer.ui.window_geometry import (
    fitted_window_geometry,
    restore_window_geometry_safely,
    save_window_geometry,
)


def test_fitted_geometry_caps_and_centers_for_small_screens() -> None:
    available = QRect(0, 0, 800, 600)
    geometry, minimum = fitted_window_geometry(
        available,
        preferred_size=QSize(1600, 1050),
        minimum_size=QSize(720, 560),
        width_fraction=0.96,
        height_fraction=0.94,
    )

    assert geometry.size() == QSize(768, 564)
    assert minimum == QSize(720, 560)
    assert available.contains(geometry)


def test_missing_geometry_uses_screen_aware_fallback(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    settings = QSettings(str(tmp_path / "missing.ini"), QSettings.Format.IniFormat)
    window = QDialog()
    qtbot.addWidget(window)

    restored = restore_window_geometry_safely(
        window,
        settings,
        "window",
        fallback_size=QSize(900, 700),
        minimum_size=QSize(600, 420),
    )

    assert not restored
    assert any(
        window.geometry().intersects(screen.availableGeometry()) for screen in qapp.screens()
    )


def test_saved_offscreen_geometry_is_recovered(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    settings = QSettings(str(tmp_path / "geometry.ini"), QSettings.Format.IniFormat)
    source = QDialog()
    source.setGeometry(50_000, 50_000, 1200, 900)
    save_window_geometry(source, settings, "window")
    source.close()

    restored = QDialog()
    qtbot.addWidget(restored)
    restore_window_geometry_safely(
        restored,
        settings,
        "window",
        fallback_size=QSize(900, 700),
        minimum_size=QSize(600, 420),
    )

    assert any(
        restored.geometry().intersects(screen.availableGeometry()) for screen in qapp.screens()
    )
    available = restored.screen().availableGeometry()
    assert restored.width() <= int(available.width() * 0.92)
    assert restored.height() <= int(available.height() * 0.90)
