"""Application branding resources owned by J-V Curve Analyzer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon, QImage

APPLICATION_ICON_PATH = Path(__file__).resolve().parents[1] / "resources" / "jv_curve_analyzer.svg"
WINDOWS_ICON_PATH = APPLICATION_ICON_PATH.with_suffix(".ico")
AUTHOR_AVATAR_PATH = APPLICATION_ICON_PATH.parent / "author" / "viktor_github_avatar.png"


def application_icon() -> QIcon:
    """Return the original package-owned J-V curve application icon."""
    return QIcon(str(APPLICATION_ICON_PATH))


def load_author_avatar() -> QImage:
    """Load the immutable packaged GitHub avatar without network access."""
    return QImage(str(AUTHOR_AVATAR_PATH))
