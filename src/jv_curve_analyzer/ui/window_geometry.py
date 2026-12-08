"""Screen-aware sizing and geometry persistence for top-level windows."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRect, QSettings, QSize
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QApplication, QWidget


def fitted_window_geometry(
    available: QRect,
    *,
    preferred_size: QSize,
    minimum_size: QSize,
    width_fraction: float = 0.92,
    height_fraction: float = 0.90,
) -> tuple[QRect, QSize]:
    """Return centered geometry and a usable minimum capped to one screen."""
    maximum_width = max(1, int(available.width() * width_fraction))
    maximum_height = max(1, int(available.height() * height_fraction))
    usable_minimum = QSize(
        min(minimum_size.width(), maximum_width),
        min(minimum_size.height(), maximum_height),
    )
    width = min(max(preferred_size.width(), usable_minimum.width()), maximum_width)
    height = min(max(preferred_size.height(), usable_minimum.height()), maximum_height)
    left = available.x() + max(0, (available.width() - width) // 2)
    top = available.y() + max(0, (available.height() - height) // 2)
    return QRect(left, top, width, height), usable_minimum


def fit_window_to_available_screen(
    window: QWidget,
    *,
    preferred_size: QSize,
    minimum_size: QSize,
    width_fraction: float = 0.92,
    height_fraction: float = 0.90,
) -> None:
    """Apply an initial size that fits the deterministic target screen."""
    screen = screen_for_window(window)
    if screen is None:
        window.setMinimumSize(minimum_size)
        window.resize(preferred_size)
        return
    geometry, usable_minimum = fitted_window_geometry(
        screen.availableGeometry(),
        preferred_size=preferred_size,
        minimum_size=minimum_size,
        width_fraction=width_fraction,
        height_fraction=height_fraction,
    )
    window.setMinimumSize(usable_minimum)
    window.setGeometry(geometry)


def restore_window_geometry_safely(
    window: QWidget,
    settings: QSettings,
    key: str,
    *,
    fallback_size: QSize,
    minimum_size: QSize | None = None,
    width_fraction: float = 0.92,
    height_fraction: float = 0.90,
) -> bool:
    """Restore saved geometry and recover windows saved on unavailable screens."""
    minimum_size = minimum_size or QSize(640, 420)
    stored = settings.value(key)
    restored = False
    if isinstance(stored, QByteArray):
        restored = window.restoreGeometry(stored)
    elif isinstance(stored, bytes):
        restored = window.restoreGeometry(QByteArray(stored))

    if not restored:
        fit_window_to_available_screen(
            window,
            preferred_size=fallback_size,
            minimum_size=minimum_size,
            width_fraction=width_fraction,
            height_fraction=height_fraction,
        )
        return False

    screens = QApplication.screens()
    geometry = window.geometry()
    target = _screen_containing_most(geometry, screens)
    if target is None:
        fit_window_to_available_screen(
            window,
            preferred_size=fallback_size,
            minimum_size=minimum_size,
            width_fraction=width_fraction,
            height_fraction=height_fraction,
        )
        return False

    available = target.availableGeometry()
    maximum_width = max(1, int(available.width() * width_fraction))
    maximum_height = max(1, int(available.height() * height_fraction))
    usable_minimum = QSize(
        min(minimum_size.width(), maximum_width),
        min(minimum_size.height(), maximum_height),
    )
    window.setMinimumSize(usable_minimum)
    width = min(max(geometry.width(), usable_minimum.width()), maximum_width)
    height = min(max(geometry.height(), usable_minimum.height()), maximum_height)
    left = min(max(geometry.x(), available.left()), available.right() - width + 1)
    top = min(max(geometry.y(), available.top()), available.bottom() - height + 1)
    window.setGeometry(left, top, width, height)
    return True


def save_window_geometry(window: QWidget, settings: QSettings, key: str) -> None:
    """Persist one top-level window geometry."""
    settings.setValue(key, window.saveGeometry())


def screen_for_window(window: QWidget) -> QScreen | None:
    """Choose the parent, current, geometry, or primary screen in that order."""
    parent = window.parentWidget()
    if parent is not None and parent.screen() is not None:
        return parent.screen()
    handle = window.windowHandle()
    if handle is not None and handle.screen() is not None:
        return handle.screen()
    center_screen = QGuiApplication.screenAt(window.frameGeometry().center())
    return center_screen or QGuiApplication.primaryScreen()


def _screen_containing_most(geometry: QRect, screens: list[QScreen]) -> QScreen | None:
    best_screen: QScreen | None = None
    best_area = 0
    for screen in screens:
        intersection = geometry.intersected(screen.availableGeometry())
        area = max(0, intersection.width()) * max(0, intersection.height())
        if area > best_area:
            best_screen = screen
            best_area = area
    return best_screen
