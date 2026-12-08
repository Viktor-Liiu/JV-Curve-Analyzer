"""Application identity, capabilities, author profile, and runtime information."""

from __future__ import annotations

import logging
import math
import platform
import sys
from collections.abc import Callable
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QLocale, QRectF, QSettings, QSize, Qt, QUrl, qVersion
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.measurement_profile import FIXED_PROFILE
from jv_curve_analyzer.i18n import current_language, tr
from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.ui.branding import application_icon, load_author_avatar
from jv_curve_analyzer.ui.window_geometry import fit_window_to_available_screen
from jv_curve_analyzer.version import (
    APPLICATION_MODE,
    AUTHOR_NAME,
    GITHUB_PROFILE_URL,
    GITHUB_USERNAME,
    RELEASE_CHANNEL,
    __release_date__,
    __version__,
)

APPLICATION_NAME = "J-V Curve Analyzer"
APPLICATION_SUBTITLE = "Batch photovoltaic current-voltage analysis"
ABOUT_PREFERRED_SIZE = QSize(1060, 780)
ABOUT_MINIMUM_SIZE = QSize(720, 520)
AUTHOR_AVATAR_SIZE = QSize(104, 104)

type UrlOpener = Callable[[QUrl], bool]

_CAPABILITIES = (
    (
        "Batch Folder Analysis",
        "Scan folders and optional subfolders, calculate photovoltaic metrics, sort by "
        "performance, and identify invalid or warning records.",
    ),
    (
        "J-V Metrics and Quality Control",
        "Calculate Voc, Jsc, FF, PCE, Vmpp, Jmpp, and Pmax using behavior validated "
        "against the Perovskite Lab Tracker reference implementation.",
    ),
    (
        "Curve Preview and Comparison",
        "Review processed single-device curves, configure plot elements and axis limits, "
        "and compare multiple curves with responsive overlays.",
    ),
    (
        "Reproducible Export",
        "Export naturally sorted CSV results and copy or save opaque or transparent PNG/SVG "
        "figures without modifying original measurement data.",
    ),
)


def runtime_versions() -> tuple[tuple[str, str], ...]:
    """Return runtime component versions in their stable display order."""
    return (
        ("Python", platform.python_version()),
        ("Qt", qVersion()),
        ("PySide6", pyside_version),
        ("Matplotlib", str(matplotlib.__version__)),
        ("NumPy", str(np.__version__)),
        ("pandas", str(pd.__version__)),
    )


def diagnostics_text(
    *,
    settings_path: str | None = None,
    log_path: str | None = None,
    current_pixel_area_cm2: float | None = None,
) -> str:
    """Return plain-text system information suitable for a bug report."""
    rows = _diagnostic_rows(
        settings_path=settings_path,
        log_path=log_path,
        current_pixel_area_cm2=_valid_pixel_area_or_default(current_pixel_area_cm2),
    )
    lines = [f"{APPLICATION_NAME} system information"]
    lines.extend(f"{label}: {_shareable_value(label, value)}" for label, value in rows)
    return "\n".join(lines)


class AboutDialog(QDialog):
    """Show product identity, author information, capabilities, and safe diagnostics."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        settings: QSettings | None = None,
        log_path: str | Path | None = None,
        current_pixel_area_cm2: float | None = None,
        url_opener: UrlOpener | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("about_dialog")
        self.setWindowTitle(tr("About {app}").format(app=APPLICATION_NAME))
        self.setWindowIcon(application_icon())
        self.setModal(True)
        self.setSizeGripEnabled(True)

        resolved_settings = settings if settings is not None else _settings_from_parent(parent)
        if resolved_settings is None:
            resolved_settings = QSettings()
        settings_file_name = resolved_settings.fileName()
        self._settings_path = settings_file_name or "Not available"
        self._log_path = (
            str(log_path) if log_path is not None else (_current_log_path() or "Not available")
        )
        if current_pixel_area_cm2 is None:
            current_pixel_area_cm2 = SettingsService(resolved_settings).pixel_area_cm2()
        self._current_pixel_area_cm2 = _valid_pixel_area_or_default(current_pixel_area_cm2)
        self._url_opener = url_opener or QDesktopServices.openUrl
        self.profile_url = GITHUB_PROFILE_URL
        self._diagnostic_rows = _diagnostic_rows(
            settings_path=self._settings_path,
            log_path=self._log_path,
            current_pixel_area_cm2=self._current_pixel_area_cm2,
        )

        self.runtime_version_labels: dict[str, QLabel] = {}
        self.technical_detail_labels: dict[str, QLabel] = {}
        self.system_info_labels: dict[str, QLabel] = {}
        self.capability_cards: dict[str, QFrame] = {}
        self.capability_description_labels: dict[str, QLabel] = {}
        self._responsive_layout_mode: str | None = None
        self._system_information_widgets: list[tuple[QLabel, QLabel]] = []
        self._technical_information_widgets: list[tuple[QLabel, QLabel]] = []
        self._author_image = QImage()
        self._author_portrait_source = "initials fallback"
        self._author_portrait_device_pixel_ratio = 0.0
        self.portrait_source = self._author_portrait_source

        self._build_ui()
        self._load_author_portrait()
        self._apply_styles()
        fit_window_to_available_screen(
            self,
            preferred_size=ABOUT_PREFERRED_SIZE,
            minimum_size=ABOUT_MINIMUM_SIZE,
            width_fraction=0.94,
            height_fraction=0.92,
        )
        self._apply_responsive_layout(self.width())

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 10)
        root_layout.setSpacing(8)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("about_scroll_area")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.content_widget = QWidget(self.scroll_area)
        self.content_widget.setObjectName("about_content")
        self.content_widget.setMinimumWidth(0)
        self.content_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        content_layout = QVBoxLayout(self.content_widget)
        content_layout.setContentsMargins(7, 6, 7, 6)
        content_layout.setSpacing(12)
        content_layout.addWidget(self._build_header(self.content_widget))
        content_layout.addWidget(self._build_description(self.content_widget))

        self.overview_widget = QWidget(self.content_widget)
        self.overview_layout = QGridLayout(self.overview_widget)
        self.overview_layout.setContentsMargins(0, 0, 0, 0)
        self.overview_layout.setSpacing(12)
        self.author_group = self._build_author_group(self.overview_widget)
        self.capabilities_group = self._build_capabilities_group(self.overview_widget)
        self.overview_layout.addWidget(self.author_group, 0, 0)
        self.overview_layout.addWidget(self.capabilities_group, 0, 1)
        self.overview_layout.setColumnStretch(0, 2)
        self.overview_layout.setColumnStretch(1, 5)
        content_layout.addWidget(self.overview_widget)
        content_layout.addWidget(self._build_information_group(self.content_widget))

        self.technical_details_button = QToolButton(self.content_widget)
        self.technical_details_button.setObjectName("technical_details_button")
        self.technical_details_button.setText(tr("Technical details"))
        self.technical_details_button.setCheckable(True)
        self.technical_details_button.setChecked(False)
        self.technical_details_button.setArrowType(Qt.ArrowType.RightArrow)
        self.technical_details_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.technical_details_button.setAccessibleName(tr("Technical details"))
        self.technical_details_button.toggled.connect(self._technical_details_toggled)
        content_layout.addWidget(self.technical_details_button)

        self.technical_details_widget = self._build_technical_details(self.content_widget)
        self.technical_details_widget.setVisible(False)
        content_layout.addWidget(self.technical_details_widget)

        self.footer_label = QLabel(
            tr("Designed for fast and reproducible photovoltaic J-V analysis.")
            + f"\n© 2026 {AUTHOR_NAME}",
            self.content_widget,
        )
        self.footer_label.setObjectName("about_footer_label")
        self.footer_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.footer_label.setWordWrap(True)
        content_layout.addWidget(self.footer_label)
        content_layout.addStretch(1)
        self.scroll_area.setWidget(self.content_widget)
        root_layout.addWidget(self.scroll_area, 1)

        self.copy_status_label = QLabel("", self)
        self.copy_status_label.setWordWrap(True)
        self.copy_status_label.setObjectName("about_copy_status")
        self.copy_status_label.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )

        self.github_profile_button = QPushButton(tr("Open GitHub Profile"), self)
        self.github_profile_button.setObjectName("open_github_profile_button")
        self.github_profile_button.setAccessibleName(
            tr("Open {author} on GitHub").format(author=AUTHOR_NAME)
        )
        self.github_profile_button.clicked.connect(self.open_github_profile)

        self.copy_system_info_button = QPushButton(tr("Copy System Info"), self)
        self.copy_system_info_button.setObjectName("copy_system_info_button")
        self.copy_system_info_button.clicked.connect(self.copy_system_info)
        # Compatibility aliases for the earlier compact About API.
        self.copy_diagnostics_button = self.copy_system_info_button

        self.close_button = QPushButton(tr("Close"), self)
        self.close_button.setObjectName("about_close_button")
        self.close_button.clicked.connect(self.reject)
        self.close_button.setDefault(True)

        self.button_box = QDialogButtonBox(self)
        self.button_box.setObjectName("about_button_box")
        self.button_box.addButton(
            self.github_profile_button,
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        self.button_box.addButton(
            self.copy_system_info_button,
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        self.button_box.addButton(self.close_button, QDialogButtonBox.ButtonRole.RejectRole)

        bottom_layout = QHBoxLayout()
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.addWidget(self.copy_status_label, 1)
        bottom_layout.addWidget(self.button_box)
        root_layout.addLayout(bottom_layout)
        self.setTabOrder(self.author_profile_button, self.github_profile_button)
        self.setTabOrder(self.github_profile_button, self.copy_system_info_button)
        self.setTabOrder(self.copy_system_info_button, self.close_button)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API name
        super().resizeEvent(event)
        self._apply_responsive_layout(event.size().width())
        self._refresh_author_portrait_for_dpi()

    def diagnostics_text(self) -> str:
        """Return the exact plain text copied by the dialog."""
        lines = [f"{APPLICATION_NAME} system information"]
        lines.extend(
            f"{label}: {_shareable_value(label, value)}" for label, value in self._diagnostic_rows
        )
        return "\n".join(lines)

    def copy_system_info(self) -> None:
        """Copy the complete safe runtime report without expanding technical details."""
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("The clipboard is unavailable")
            text = self.diagnostics_text()
            clipboard.setText(text)
            if clipboard.text() != text:
                raise RuntimeError("The clipboard did not accept the system information")
        except OSError, RuntimeError, TypeError, ValueError:
            logging.getLogger(__name__).exception("Could not copy system information")
            self.copy_status_label.setText(tr("Could not copy system information. Try again."))
            return
        self.copy_status_label.setText(tr("System information copied"))

    def copy_diagnostics(self) -> None:
        """Compatibility wrapper for the earlier action name."""
        self.copy_system_info()

    def open_github_profile(self) -> None:
        """Open the verified profile URL or show one nonfatal warning."""
        try:
            opened = self._url_opener(QUrl(self.profile_url))
        except OSError, RuntimeError, TypeError, ValueError:
            opened = False
        if opened:
            return
        QMessageBox.warning(
            self,
            tr("Could Not Open GitHub"),
            tr("The GitHub profile could not be opened in the default browser."),
        )

    def _build_header(self, parent: QWidget) -> QFrame:
        header = QFrame(parent)
        header.setObjectName("about_header")
        header.setFrameShape(QFrame.Shape.StyledPanel)
        self.header_layout = QGridLayout(header)
        self.header_layout.setContentsMargins(15, 14, 15, 14)
        self.header_layout.setSpacing(18)

        self.icon_label = QLabel(header)
        self.icon_label.setObjectName("about_icon_label")
        self.icon_label.setFixedSize(QSize(96, 96))
        self.icon_label.setPixmap(application_icon().pixmap(QSize(92, 92)))
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setAccessibleName(tr("{app} application icon").format(app=APPLICATION_NAME))
        self.header_layout.addWidget(self.icon_label, 0, 0)

        self.header_text_widget = QWidget(header)
        text_layout = QVBoxLayout(self.header_text_widget)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(5)
        text_layout.addStretch(1)

        self.title_label = QLabel(APPLICATION_NAME, header)
        self.title_label.setObjectName("about_title")
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        title_font = QFont(self.title_label.font())
        title_font.setPointSize(22)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        text_layout.addWidget(self.title_label)

        self.subtitle_label = QLabel(tr(APPLICATION_SUBTITLE), header)
        self.subtitle_label.setObjectName("about_subtitle")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        text_layout.addWidget(self.subtitle_label)

        self.badges_layout = QGridLayout()
        self.badges_layout.setContentsMargins(0, 0, 0, 0)
        self.badges_layout.setSpacing(8)
        self.version_label = _badge(
            tr("Version {version}").format(version=__version__),
            "about_version_badge",
            self.header_text_widget,
        )
        self.channel_badge = _badge(
            tr(RELEASE_CHANNEL),
            "about_release_channel_badge",
            self.header_text_widget,
        )
        self.mode_badge = _badge(
            tr(APPLICATION_MODE),
            "about_mode_badge",
            self.header_text_widget,
        )
        self.badges = (self.version_label, self.channel_badge, self.mode_badge)
        self._reflow_badges("wide")
        text_layout.addLayout(self.badges_layout)
        text_layout.addStretch(1)
        self.header_layout.addWidget(self.header_text_widget, 0, 1)
        self.header_layout.setColumnStretch(1, 1)
        return header

    def _build_description(self, parent: QWidget) -> QFrame:
        panel = QFrame(parent)
        panel.setObjectName("about_description_panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(7)

        self.description_label = QLabel(
            tr(
                "A local photovoltaic-data application for scanning measurement folders, "
                "calculating validated J-V metrics, reviewing single and overlaid curves, "
                "performing quality-control checks, and producing reproducible tabular and "
                "graphical exports without modifying the original measurement files."
            ),
            panel,
        )
        self.description_label.setObjectName("about_description")
        self.description_label.setWordWrap(True)
        self.description_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.description_label)

        self.attribution_label = QLabel(
            tr(
                "Scientific J-V behavior is validated against the Perovskite Lab Tracker reference "
                "implementation. J-V Curve Analyzer remains a standalone application; Perovskite "
                "Lab Tracker is not a runtime dependency."
            ),
            panel,
        )
        self.attribution_label.setObjectName("standalone_attribution")
        self.attribution_label.setWordWrap(True)
        self.attribution_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.attribution_label)
        return panel

    def _build_author_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("Author"), parent)
        group.setObjectName("about_author_group")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 20, 16, 14)
        layout.setSpacing(6)

        self.author_portrait_label = QLabel(group)
        self.author_portrait_label.setObjectName("about_author_portrait")
        self.author_portrait_label.setFixedSize(AUTHOR_AVATAR_SIZE)
        self.author_portrait_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.author_portrait_label.setAccessibleName(
            tr("GitHub avatar for {author}").format(author=AUTHOR_NAME)
        )

        heading = QLabel(tr("Developed by"), group)
        heading.setObjectName("about_author_heading")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.author_label = QLabel(AUTHOR_NAME, group)
        self.author_label.setObjectName("about_author")
        self.author_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.author_label.setWordWrap(True)
        author_font = QFont(self.author_label.font())
        author_font.setPointSize(12)
        author_font.setBold(True)
        self.author_label.setFont(author_font)

        self.github_link_label = QLabel(
            f'<a href="{GITHUB_PROFILE_URL}">@{GITHUB_USERNAME}</a>',
            group,
        )
        self.github_link_label.setObjectName("about_github_link")
        self.github_link_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.github_link_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.github_link_label.setOpenExternalLinks(False)
        self.github_link_label.setAccessibleName(
            tr("Open GitHub profile for {username}").format(username=GITHUB_USERNAME)
        )
        self.github_link_label.linkActivated.connect(lambda _url: self.open_github_profile())

        self.author_profile_button = QPushButton(tr("Open GitHub Profile"), group)
        self.author_profile_button.setObjectName("author_card_github_profile_button")
        self.author_profile_button.setAccessibleName(
            tr("Open {author} on GitHub").format(author=AUTHOR_NAME)
        )
        self.author_profile_button.clicked.connect(self.open_github_profile)

        layout.addWidget(self.author_portrait_label, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(heading)
        layout.addWidget(self.author_label)
        layout.addWidget(self.github_link_label)
        layout.addSpacing(4)
        layout.addWidget(self.author_profile_button)
        layout.addStretch(1)
        return group

    def _load_author_portrait(self) -> None:
        """Load the bundled avatar once, falling back only for a missing/corrupt asset."""
        image = load_author_avatar()
        self.set_author_portrait(image, source="packaged local GitHub avatar")

    def set_author_portrait(self, image: QImage, *, source: str) -> None:
        """Render a local avatar or a neutral initials fallback."""
        if image.isNull():
            self._author_image = QImage()
            self._author_portrait_source = "initials fallback"
        else:
            self._author_image = image.copy()
            self._author_portrait_source = source
        self.portrait_source = self._author_portrait_source
        self._author_portrait_device_pixel_ratio = 0.0
        self._refresh_author_portrait_for_dpi()

    def _refresh_author_portrait_for_dpi(self) -> None:
        if not hasattr(self, "author_portrait_label"):
            return
        device_pixel_ratio = max(1.0, float(self.devicePixelRatioF()))
        if math.isclose(
            device_pixel_ratio,
            self._author_portrait_device_pixel_ratio,
            rel_tol=0.0,
            abs_tol=0.01,
        ):
            return
        if self._author_image.isNull():
            pixmap = render_initials_portrait(
                "VL",
                AUTHOR_AVATAR_SIZE,
                device_pixel_ratio=device_pixel_ratio,
            )
        else:
            pixmap = render_circular_portrait(
                self._author_image,
                AUTHOR_AVATAR_SIZE,
                device_pixel_ratio=device_pixel_ratio,
            )
        self.author_portrait_label.setPixmap(pixmap)
        self.author_portrait_label.setProperty("portraitSource", self._author_portrait_source)
        self.author_portrait_label.setAccessibleDescription(
            tr("Author avatar source: {source}").format(source=tr(self._author_portrait_source))
        )
        self._author_portrait_device_pixel_ratio = device_pixel_ratio

    def _build_capabilities_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("Capability Overview"), parent)
        group.setObjectName("about_capabilities_group")
        self.capabilities_layout = QGridLayout(group)
        self.capabilities_layout.setContentsMargins(12, 18, 12, 12)
        self.capabilities_layout.setHorizontalSpacing(10)
        self.capabilities_layout.setVerticalSpacing(10)
        for index, (title, description) in enumerate(_CAPABILITIES):
            card, description_label = _capability_panel(tr(title), tr(description), group)
            self.capability_cards[title] = card
            self.capability_description_labels[title] = description_label
            self.capabilities_layout.addWidget(card, index // 2, index % 2)
        self.capabilities_layout.setColumnStretch(0, 1)
        self.capabilities_layout.setColumnStretch(1, 1)
        return group

    def _build_information_group(self, parent: QWidget) -> QGroupBox:
        group = QGroupBox(tr("System and Application Information"), parent)
        self.information_group = group
        group.setObjectName("about_system_info_group")
        self.system_information_layout = QGridLayout(group)
        self.system_information_layout.setContentsMargins(14, 18, 14, 12)
        self.system_information_layout.setHorizontalSpacing(16)
        self.system_information_layout.setVerticalSpacing(7)

        version_map = dict(runtime_versions())
        rows = (
            (("Version", __version__), ("Release channel", tr(RELEASE_CHANNEL))),
            (("Release date", _display_release_date()), ("Author", AUTHOR_NAME)),
            (("Python", version_map["Python"]), ("PySide6", version_map["PySide6"])),
            (("Qt", version_map["Qt"]), ("Platform", platform.platform())),
            (
                (
                    "Default pixel area",
                    _format_pixel_area(FIXED_PROFILE.default_pixel_area_cm2),
                ),
                ("Application mode", tr(APPLICATION_MODE)),
            ),
            (
                (
                    "Measurement profile",
                    tr("{voltage}, {current}, voltage inverted, current normal").format(
                        voltage=FIXED_PROFILE.voltage_column, current=FIXED_PROFILE.current_column
                    ),
                ),
                ("Settings path", self._settings_path),
            ),
            (
                ("Current pixel area", _format_pixel_area(self._current_pixel_area_cm2)),
                ("Log path", self._log_path),
            ),
        )
        for row, pair in enumerate(rows):
            for side, (label_text, value_text) in enumerate(pair):
                column = side * 2
                key = QLabel(tr(label_text), group)
                key.setObjectName("about_system_info_key")
                key_font = QFont(key.font())
                key_font.setBold(True)
                key.setFont(key_font)
                value = QLabel(
                    tr("Not available") if value_text == "Not available" else value_text, group
                )
                value.setObjectName("about_system_info_value")
                value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                value.setWordWrap(True)
                value.setMinimumWidth(0)
                value.setSizePolicy(
                    QSizePolicy.Policy.Ignored,
                    QSizePolicy.Policy.Preferred,
                )
                self.system_info_labels[label_text] = value
                self._system_information_widgets.append((key, value))
                self.system_information_layout.addWidget(
                    key,
                    row,
                    column,
                    Qt.AlignmentFlag.AlignTop,
                )
                self.system_information_layout.addWidget(value, row, column + 1)
                self.system_information_layout.setColumnStretch(column + 1, 1)

        self.release_date_label = self.system_info_labels["Release date"]
        self.runtime_version_labels.update(
            {name: self.system_info_labels[name] for name in ("Python", "Qt", "PySide6")}
        )
        self.technical_detail_labels.update(
            {
                "Settings path": self.system_info_labels["Settings path"],
                "Current pixel area": self.system_info_labels["Current pixel area"],
            }
        )

        self.profile_summary_label = QLabel(self._profile_summary(), group)
        self.profile_summary_label.setObjectName("fixed_profile_summary")
        self.profile_summary_label.setVisible(False)
        self.profile_value_labels = {
            "Voltage column": _hidden_label(FIXED_PROFILE.voltage_column, group),
            "Current column": _hidden_label(FIXED_PROFILE.current_column, group),
            "Voltage sign": _hidden_label(tr("Inverted"), group),
            "Current sign": _hidden_label(tr("Normal"), group),
            "Default pixel area": _hidden_label(
                f"{FIXED_PROFILE.default_pixel_area_cm2:.3f} cm²",
                group,
            ),
            "Illumination": _hidden_label(
                f"{FIXED_PROFILE.illumination_mw_cm2:g} mW cm⁻²",
                group,
            ),
            "View": _hidden_label(tr("Processed view only"), group),
        }
        return group

    def _build_technical_details(self, parent: QWidget) -> QFrame:
        frame = QFrame(parent)
        frame.setObjectName("technical_details")
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        self.technical_details_layout = QGridLayout(frame)
        self.technical_details_layout.setContentsMargins(14, 10, 14, 10)
        self.technical_details_layout.setHorizontalSpacing(16)
        self.technical_details_layout.setVerticalSpacing(6)

        details = (
            ("Matplotlib", str(matplotlib.__version__)),
            ("NumPy", str(np.__version__)),
            ("pandas", str(pd.__version__)),
            ("Executable path", sys.executable),
            ("Log path", self._log_path),
        )
        for row, (label_text, value_text) in enumerate(details):
            key = QLabel(tr(label_text), frame)
            key_font = QFont(key.font())
            key_font.setBold(True)
            key.setFont(key_font)
            key.setWordWrap(True)
            key.setMinimumWidth(0)
            key.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value = QLabel(
                tr("Not available") if value_text == "Not available" else value_text, frame
            )
            value.setWordWrap(True)
            value.setMinimumWidth(0)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.technical_detail_labels[label_text] = value
            if label_text in {"Matplotlib", "NumPy", "pandas"}:
                self.runtime_version_labels[label_text] = value
            self._technical_information_widgets.append((key, value))
            self.technical_details_layout.addWidget(
                key,
                row,
                0,
                Qt.AlignmentFlag.AlignTop,
            )
            self.technical_details_layout.addWidget(value, row, 1)
        self.technical_details_layout.setColumnStretch(1, 1)
        return frame

    def _apply_responsive_layout(self, width: int) -> None:
        """Reflow dense About sections when screen fitting yields a narrow dialog."""
        if width < 600:
            mode = "narrow"
        elif width < 840:
            mode = "compact"
        else:
            mode = "wide"
        if mode == self._responsive_layout_mode:
            return
        self._responsive_layout_mode = mode
        self._reflow_badges(mode)

        self.header_layout.removeWidget(self.icon_label)
        self.header_layout.removeWidget(self.header_text_widget)
        self.header_layout.setColumnStretch(0, 0)
        self.header_layout.setColumnStretch(1, 0)
        if mode == "wide":
            self.header_layout.addWidget(self.icon_label, 0, 0)
            self.header_layout.addWidget(self.header_text_widget, 0, 1)
            self.header_layout.setColumnStretch(1, 1)
        else:
            self.header_layout.addWidget(
                self.icon_label,
                0,
                0,
                Qt.AlignmentFlag.AlignHCenter,
            )
            self.header_layout.addWidget(self.header_text_widget, 1, 0)
            self.header_layout.setColumnStretch(0, 1)

        self.overview_layout.removeWidget(self.author_group)
        self.overview_layout.removeWidget(self.capabilities_group)
        self.overview_layout.setColumnStretch(0, 0)
        self.overview_layout.setColumnStretch(1, 0)
        if mode == "wide":
            self.overview_layout.addWidget(self.author_group, 0, 0)
            self.overview_layout.addWidget(self.capabilities_group, 0, 1)
            self.overview_layout.setColumnStretch(0, 2)
            self.overview_layout.setColumnStretch(1, 5)
        else:
            self.overview_layout.addWidget(self.author_group, 0, 0)
            self.overview_layout.addWidget(self.capabilities_group, 1, 0)
            self.overview_layout.setColumnStretch(0, 1)

        capability_columns = 1 if mode == "narrow" else 2
        cards = tuple(self.capability_cards[title] for title, _description in _CAPABILITIES)
        for card in cards:
            self.capabilities_layout.removeWidget(card)
        self.capabilities_layout.setColumnStretch(0, 0)
        self.capabilities_layout.setColumnStretch(1, 0)
        for index, card in enumerate(cards):
            self.capabilities_layout.addWidget(
                card,
                index // capability_columns,
                index % capability_columns,
            )
        for column in range(capability_columns):
            self.capabilities_layout.setColumnStretch(column, 1)

        information_columns = 1 if mode == "narrow" else 2
        self.information_group.setTitle(
            tr("System Information")
            if mode == "narrow"
            else tr("System and Application Information")
        )
        for key, value in self._system_information_widgets:
            self.system_information_layout.removeWidget(key)
            self.system_information_layout.removeWidget(value)
        for column in range(4):
            self.system_information_layout.setColumnStretch(column, 0)
        for index, (key, value) in enumerate(self._system_information_widgets):
            pair_row = index // information_columns
            pair_column = (index % information_columns) * 2
            self.system_information_layout.addWidget(
                key,
                pair_row,
                pair_column,
                Qt.AlignmentFlag.AlignTop,
            )
            self.system_information_layout.addWidget(value, pair_row, pair_column + 1)
            self.system_information_layout.setColumnStretch(pair_column + 1, 1)

        for key, value in self._technical_information_widgets:
            self.technical_details_layout.removeWidget(key)
            self.technical_details_layout.removeWidget(value)
        self.technical_details_layout.setColumnStretch(0, 0)
        self.technical_details_layout.setColumnStretch(1, 0)
        for index, (key, value) in enumerate(self._technical_information_widgets):
            if mode == "narrow":
                self.technical_details_layout.addWidget(key, index * 2, 0)
                self.technical_details_layout.addWidget(value, index * 2 + 1, 0)
            else:
                self.technical_details_layout.addWidget(
                    key,
                    index,
                    0,
                    Qt.AlignmentFlag.AlignTop,
                )
                self.technical_details_layout.addWidget(value, index, 1)
        self.technical_details_layout.setColumnStretch(
            0 if mode == "narrow" else 1,
            1,
        )

        self.button_box.setOrientation(
            Qt.Orientation.Vertical if mode == "narrow" else Qt.Orientation.Horizontal
        )

    def _reflow_badges(self, mode: str) -> None:
        for badge in self.badges:
            self.badges_layout.removeWidget(badge)
        for row in range(3):
            self.badges_layout.setRowStretch(row, 0)
        for column in range(4):
            self.badges_layout.setColumnStretch(column, 0)

        alignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if mode == "wide":
            for column, badge in enumerate(self.badges):
                self.badges_layout.addWidget(badge, 0, column, alignment)
            self.badges_layout.setColumnStretch(3, 1)
        elif mode == "compact":
            self.badges_layout.addWidget(self.version_label, 0, 0, alignment)
            self.badges_layout.addWidget(self.channel_badge, 0, 1, alignment)
            self.badges_layout.addWidget(self.mode_badge, 1, 0, 1, 2, alignment)
            self.badges_layout.setColumnStretch(2, 1)
        else:
            for row, badge in enumerate(self.badges):
                self.badges_layout.addWidget(badge, row, 0, alignment)
            self.badges_layout.setColumnStretch(1, 1)

    def _technical_details_toggled(self, expanded: bool) -> None:
        self.technical_details_button.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.technical_details_widget.setVisible(expanded)

    @staticmethod
    def _profile_summary() -> str:
        return (
            f"CSV columns: {FIXED_PROFILE.voltage_column} and {FIXED_PROFILE.current_column}. "
            "Voltage is inverted; current sign is normal. "
            f"Default pixel area is {FIXED_PROFILE.default_pixel_area_cm2:.3f} cm²; "
            f"illumination is {FIXED_PROFILE.illumination_mw_cm2:g} mW cm⁻²; "
            f"semantic scan direction is {FIXED_PROFILE.semantic_scan_direction}."
        )

    def _apply_styles(self) -> None:
        self.setStyleSheet("""
            QFrame#about_header,
            QFrame#about_description_panel,
            QFrame#technical_details,
            QFrame#about_capability_card {
                border: 1px solid palette(mid);
                border-radius: 7px;
                background: palette(base);
            }
            QLabel#about_version_badge {
                color: white;
                background: #2563a8;
                border-radius: 8px;
                padding: 3px 9px;
                font-weight: 600;
            }
            QLabel#about_release_channel_badge {
                color: #174c2c;
                background: #dff3e6;
                border: 1px solid #9bc9aa;
                border-radius: 8px;
                padding: 3px 9px;
                font-weight: 600;
            }
            QLabel#about_mode_badge {
                color: #3e4650;
                background: #edf0f4;
                border: 1px solid #c9ced6;
                border-radius: 8px;
                padding: 3px 9px;
            }
            QLabel#about_author_portrait {
                background: transparent;
                border: none;
            }
            QLabel#about_capability_title {
                font-weight: 600;
            }
            QLabel#standalone_attribution {
                color: palette(mid);
            }
            QLabel#about_footer_label {
                color: palette(mid);
            }
            """)


def _display_release_date() -> str:
    """Localize only the on-screen date, never the version metadata or report."""
    if current_language() == "en":
        return __release_date__
    date = QLocale("en_US").toDate(__release_date__, "MMMM d, yyyy")
    if not date.isValid():
        return __release_date__
    return QLocale(current_language()).toString(date, QLocale.FormatType.LongFormat)


def _diagnostic_rows(
    *,
    settings_path: str | None,
    log_path: str | None,
    current_pixel_area_cm2: float,
) -> tuple[tuple[str, str], ...]:
    return (
        ("Application name", APPLICATION_NAME),
        ("Application version", __version__),
        ("Release date", __release_date__),
        ("Release channel", RELEASE_CHANNEL),
        ("Author", AUTHOR_NAME),
        ("GitHub profile", GITHUB_PROFILE_URL),
        *runtime_versions(),
        ("Platform", platform.platform()),
        ("Executable path", sys.executable),
        ("Settings path", settings_path or "Not available"),
        ("Log path", log_path or "Not available"),
        (
            "Default pixel area",
            _format_pixel_area(FIXED_PROFILE.default_pixel_area_cm2),
        ),
        ("Current pixel area", _format_pixel_area(current_pixel_area_cm2)),
        ("Measurement profile", _measurement_profile_text()),
        ("Application mode", APPLICATION_MODE),
    )


def _measurement_profile_text() -> str:
    return (
        f"{FIXED_PROFILE.voltage_column}, {FIXED_PROFILE.current_column}, "
        "voltage inverted, current normal"
    )


def _shareable_value(label: str, value: str) -> str:
    """Keep machine/user/network paths out of the report intended for sharing."""
    if label in {"Executable path", "Settings path", "Log path"} and value != "Not available":
        return "[redacted; visible locally in About]"
    return value


def _format_pixel_area(value: float) -> str:
    return f"{value:.6g} cm²"


def _valid_pixel_area_or_default(value: float | None) -> float:
    if value is None or isinstance(value, bool):
        return FIXED_PROFILE.default_pixel_area_cm2
    try:
        parsed = float(value)
    except TypeError, ValueError, OverflowError:
        return FIXED_PROFILE.default_pixel_area_cm2
    if not math.isfinite(parsed) or parsed <= 0.0:
        return FIXED_PROFILE.default_pixel_area_cm2
    return parsed


def _badge(text: str, object_name: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName(object_name)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    preferred_text_width = label.fontMetrics().horizontalAdvance(text) + 22
    label.setMinimumWidth(min(220, max(96, preferred_text_width)))
    label.setMinimumHeight(label.fontMetrics().height() + 10)
    label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
    return label


def render_circular_portrait(
    image: QImage,
    size: QSize = AUTHOR_AVATAR_SIZE,
    *,
    device_pixel_ratio: float = 1.0,
) -> QPixmap:
    """Center-crop an image into a smooth circular DPI-aware pixmap."""
    if image.isNull() or size.width() <= 0 or size.height() <= 0:
        return QPixmap()
    device_pixel_ratio = _valid_device_pixel_ratio(device_pixel_ratio)
    physical_size = QSize(
        max(1, round(size.width() * device_pixel_ratio)),
        max(1, round(size.height() * device_pixel_ratio)),
    )
    output = QImage(physical_size, QImage.Format.Format_ARGB32_Premultiplied)
    output.fill(Qt.GlobalColor.transparent)
    target = QRectF(
        0.0,
        0.0,
        float(physical_size.width()),
        float(physical_size.height()),
    )
    source = _center_crop_rect(image.size(), physical_size)
    inset = max(1.0, device_pixel_ratio)
    portrait_path = QPainterPath()
    portrait_path.addEllipse(target.adjusted(inset, inset, -inset, -inset))

    painter = QPainter(output)
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
    )
    painter.setClipPath(portrait_path)
    painter.drawImage(target, image, source)
    painter.setClipping(False)
    painter.setPen(QPen(QColor("#87929c"), 1.5 * device_pixel_ratio))
    painter.drawPath(portrait_path)
    painter.end()

    pixmap = QPixmap.fromImage(output)
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    return pixmap


def render_initials_portrait(
    initials: str,
    size: QSize = AUTHOR_AVATAR_SIZE,
    *,
    device_pixel_ratio: float = 1.0,
) -> QPixmap:
    """Render a neutral DPI-aware fallback without another image resource."""
    device_pixel_ratio = _valid_device_pixel_ratio(device_pixel_ratio)
    physical_size = QSize(
        max(1, round(size.width() * device_pixel_ratio)),
        max(1, round(size.height() * device_pixel_ratio)),
    )
    output = QImage(physical_size, QImage.Format.Format_ARGB32_Premultiplied)
    output.fill(Qt.GlobalColor.transparent)
    painter = QPainter(output)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    inset = max(1.0, device_pixel_ratio)
    target = QRectF(
        inset,
        inset,
        float(physical_size.width()) - (2.0 * inset),
        float(physical_size.height()) - (2.0 * inset),
    )
    painter.setPen(QPen(QColor("#87929c"), 1.5 * device_pixel_ratio))
    painter.setBrush(QColor("#d9dee3"))
    painter.drawEllipse(target)
    font = QFont(painter.font())
    font.setBold(True)
    font.setPixelSize(max(10, round(physical_size.height() * 0.25)))
    painter.setFont(font)
    painter.setPen(QColor("#34404a"))
    painter.drawText(target, Qt.AlignmentFlag.AlignCenter, initials)
    painter.end()

    pixmap = QPixmap.fromImage(output)
    pixmap.setDevicePixelRatio(device_pixel_ratio)
    return pixmap


def _center_crop_rect(source: QSize, target: QSize) -> QRectF:
    source_ratio = source.width() / source.height()
    target_ratio = target.width() / target.height()
    if source_ratio > target_ratio:
        crop_width = source.height() * target_ratio
        return QRectF(
            (source.width() - crop_width) / 2.0,
            0.0,
            crop_width,
            float(source.height()),
        )
    crop_height = source.width() / target_ratio
    return QRectF(
        0.0,
        (source.height() - crop_height) / 2.0,
        float(source.width()),
        crop_height,
    )


def _valid_device_pixel_ratio(value: float) -> float:
    return value if math.isfinite(value) and value > 0.0 else 1.0


def _capability_panel(
    title: str,
    description: str,
    parent: QWidget,
) -> tuple[QFrame, QLabel]:
    panel = QFrame(parent)
    panel.setObjectName("about_capability_card")
    panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(5)
    title_label = QLabel(title, panel)
    title_label.setObjectName("about_capability_title")
    title_label.setWordWrap(True)
    title_label.setMinimumWidth(0)
    title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    description_label = QLabel(description, panel)
    description_label.setObjectName("about_capability_description")
    description_label.setWordWrap(True)
    description_label.setMinimumWidth(0)
    description_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    layout.addWidget(title_label)
    layout.addWidget(description_label)
    layout.addStretch(1)
    return panel, description_label


def _hidden_label(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setVisible(False)
    return label


def _settings_from_parent(parent: QWidget | None) -> QSettings | None:
    settings_service = getattr(parent, "settings_service", None)
    settings = getattr(settings_service, "settings", None)
    return settings if isinstance(settings, QSettings) else None


def _current_log_path() -> str | None:
    for handler in logging.getLogger().handlers:
        filename = getattr(handler, "baseFilename", None)
        if isinstance(filename, str) and filename:
            return filename
    return None
