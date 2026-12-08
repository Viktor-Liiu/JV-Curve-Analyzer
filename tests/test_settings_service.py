from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QByteArray, QSettings

from jv_curve_analyzer.core.measurement_profile import DEFAULT_PIXEL_AREA_CM2
from jv_curve_analyzer.services.settings_service import (
    CURRENT_UI_LAYOUT_VERSION,
    DETAIL_SPLITTER_STATE_KEY,
    DETAILS_BODY_MAXIMUM_HEIGHT,
    DETAILS_BODY_MINIMUM_HEIGHT,
    DETAILS_LAST_EXPANDED_HEIGHT_KEY,
    HORIZONTAL_SPLITTER_STATE_KEY,
    LAST_FOLDER_KEY,
    PIXEL_AREA_KEY,
    PIXEL_AREA_MAX_CM2,
    PIXEL_AREA_MIN_CM2,
    RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM,
    TABLE_COLUMN_WIDTHS_KEY,
    SettingsService,
)


def _service(tmp_path: Path) -> SettingsService:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.clear()
    return SettingsService(settings)


def test_qbytearray_and_bytes_states_round_trip_safely(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.set_main_window_geometry(QByteArray(b"geometry"))
    service.settings.setValue(HORIZONTAL_SPLITTER_STATE_KEY, b"horizontal")
    service.settings.setValue(DETAIL_SPLITTER_STATE_KEY, "invalid")

    assert service.main_window_geometry() == QByteArray(b"geometry")
    assert service.horizontal_splitter_state() == QByteArray(b"horizontal")
    assert service.detail_splitter_state() is None


def test_remembered_folder_is_syntactic_and_retained_while_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    remembered = tmp_path / "Disconnected drive" / "Measurements"
    expected = Path(os.path.normpath(os.path.abspath(remembered)))

    service.set_last_folder(remembered)

    def unexpected_probe(_path: Path) -> bool:
        raise AssertionError("remembered-folder settings must not query the filesystem")

    monkeypatch.setattr(Path, "exists", unexpected_probe)
    monkeypatch.setattr(Path, "is_dir", unexpected_probe)

    assert service.last_folder() == expected
    assert service.settings.value(LAST_FOLDER_KEY) == str(expected)

    service.set_last_folder(None)
    assert service.last_folder() is None
    with pytest.raises(ValueError, match="invalid"):
        service.set_last_folder("")


def test_export_directory_is_syntactic_and_retained_while_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    exported = tmp_path / "Disconnected drive" / "plots"
    expected = Path(os.path.normpath(os.path.abspath(exported)))

    service.set_plot_export_directory(exported)

    def unexpected_probe(_path: Path) -> bool:
        raise AssertionError("export-directory settings must not query the filesystem")

    monkeypatch.setattr(Path, "exists", unexpected_probe)
    monkeypatch.setattr(Path, "is_dir", unexpected_probe)

    assert service.plot_export_directory() == expected
    with pytest.raises(ValueError, match="invalid"):
        service.set_plot_export_directory("")


@pytest.mark.parametrize(
    ("stored", "expected"),
    (
        (DETAILS_BODY_MINIMUM_HEIGHT, DETAILS_BODY_MINIMUM_HEIGHT),
        (200.0, 200),
        (str(DETAILS_BODY_MAXIMUM_HEIGHT), DETAILS_BODY_MAXIMUM_HEIGHT),
        (True, None),
        (DETAILS_BODY_MINIMUM_HEIGHT - 1, None),
        (DETAILS_BODY_MAXIMUM_HEIGHT + 1, None),
        ("not-a-height", None),
        ("200.5", None),
    ),
)
def test_details_last_expanded_height_is_strictly_validated(
    tmp_path: Path,
    stored: object,
    expected: int | None,
) -> None:
    service = _service(tmp_path)
    service.settings.setValue(DETAILS_LAST_EXPANDED_HEIGHT_KEY, stored)

    assert service.details_last_expanded_height() == expected


def test_layout_v3_and_details_height_round_trip_with_typed_setter(tmp_path: Path) -> None:
    service = _service(tmp_path)

    assert CURRENT_UI_LAYOUT_VERSION == 3
    assert service.layout_version() == 0
    assert service.details_last_expanded_height() is None

    service.set_layout_version()
    service.set_details_last_expanded_height(220)
    service.sync()

    reopened = SettingsService(
        QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    )
    assert reopened.layout_version() == 3
    assert reopened.details_last_expanded_height() == 220

    with pytest.raises(TypeError, match="integer"):
        service.set_details_last_expanded_height(True)
    with pytest.raises(TypeError, match="integer"):
        service.set_details_last_expanded_height(200.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="between"):
        service.set_details_last_expanded_height(DETAILS_BODY_MINIMUM_HEIGHT - 1)


def test_pixel_area_defaults_validates_range_and_round_trips(tmp_path: Path) -> None:
    service = _service(tmp_path)
    assert service.pixel_area_cm2() == DEFAULT_PIXEL_AREA_CM2

    for invalid in ("bad", float("nan"), 0, PIXEL_AREA_MIN_CM2 / 2, PIXEL_AREA_MAX_CM2 + 1):
        service.settings.setValue(PIXEL_AREA_KEY, invalid)
        assert service.pixel_area_cm2() == DEFAULT_PIXEL_AREA_CM2

    service.set_pixel_area_cm2(PIXEL_AREA_MIN_CM2)
    assert service.pixel_area_cm2() == PIXEL_AREA_MIN_CM2
    service.set_pixel_area_cm2(PIXEL_AREA_MAX_CM2)
    assert service.pixel_area_cm2() == PIXEL_AREA_MAX_CM2
    with pytest.raises(ValueError, match="Pixel area"):
        service.set_pixel_area_cm2(float("inf"))


def test_table_widths_are_exactly_five_positive_values(tmp_path: Path) -> None:
    service = _service(tmp_path)
    assert service.table_column_widths() is None

    service.set_table_column_widths([220, 100, 130, 90, 100])
    assert service.table_column_widths() == (220, 100, 130, 90, 100)

    with pytest.raises(ValueError, match="Exactly 5"):
        service.set_table_column_widths([100, 100])
    service.settings.setValue(TABLE_COLUMN_WIDTHS_KEY, [100, 0, 100, 100, 100])
    assert service.table_column_widths() is None

    service.settings.setValue(
        TABLE_COLUMN_WIDTHS_KEY,
        [100, RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM + 1, 100, 100, 100],
    )
    assert service.table_column_widths() is None


def test_service_never_creates_include_subfolders_setting(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.set_pixel_area_cm2(0.049)
    service.set_table_column_widths([200, 100, 100, 100, 100])
    service.sync()

    assert not any("subfolder" in key.casefold() for key in service.settings.allKeys())
