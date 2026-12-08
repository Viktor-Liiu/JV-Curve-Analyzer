"""Typed access to the analyzer's stable QSettings keys."""

from __future__ import annotations

import math
import os
from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings

from jv_curve_analyzer.core.measurement_profile import DEFAULT_PIXEL_AREA_CM2
from jv_curve_analyzer.plotting.plot_limits import PlotLimits
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions

MAIN_WINDOW_GEOMETRY_KEY = "windows/main/geometry"
HORIZONTAL_SPLITTER_STATE_KEY = "windows/main/horizontal_splitter"
DETAIL_SPLITTER_STATE_KEY = "windows/main/detail_splitter"
LAST_FOLDER_KEY = "folders/last_selected"
PIXEL_AREA_KEY = "analysis/pixel_area_cm2"
PLOT_EXPORT_DIRECTORY_KEY = "exports/plot_directory"
QUICK_ACCESS_CUSTOM_PATHS_KEY = "quick_access/custom_paths"
TABLE_COLUMN_WIDTHS_KEY = "windows/main/results_table_widths"
DETAILS_EXPANDED_KEY = "windows/main/details_expanded"
DETAILS_LAST_EXPANDED_HEIGHT_KEY = "details/last_expanded_height"
UI_LAYOUT_VERSION_KEY = "ui/layout_version"
PLOT_OPTIONS_KEY_PREFIX = "plot/options"
PLOT_SHOW_VOC_MARKER_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_voc_marker"
PLOT_SHOW_JSC_MARKER_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_jsc_marker"
PLOT_SHOW_MPP_MARKER_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_mpp_marker"
PLOT_SHOW_PMAX_AREA_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_pmax_area"
PLOT_SHOW_IDEAL_RECTANGLE_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_ideal_rectangle"
PLOT_SHOW_LEGEND_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_legend"
PLOT_SHOW_GRID_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_grid"
PLOT_SHOW_METRICS_BOX_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_metrics_box"
PLOT_SHOW_METRIC_VOC_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_metric_voc"
PLOT_SHOW_METRIC_JSC_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_metric_jsc"
PLOT_SHOW_METRIC_FF_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_metric_ff"
PLOT_SHOW_METRIC_PCE_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/show_metric_pce"
PLOT_TRANSPARENT_BACKGROUND_KEY = f"{PLOT_OPTIONS_KEY_PREFIX}/transparent_background"
PLOT_LIMITS_KEY_PREFIX = "plot/limits"
PLOT_LIMITS_AUTO_KEY = f"{PLOT_LIMITS_KEY_PREFIX}/auto"
PLOT_LIMITS_X_MIN_KEY = f"{PLOT_LIMITS_KEY_PREFIX}/x_min"
PLOT_LIMITS_X_MAX_KEY = f"{PLOT_LIMITS_KEY_PREFIX}/x_max"
PLOT_LIMITS_Y_MIN_KEY = f"{PLOT_LIMITS_KEY_PREFIX}/y_min"
PLOT_LIMITS_Y_MAX_KEY = f"{PLOT_LIMITS_KEY_PREFIX}/y_max"

PIXEL_AREA_MIN_CM2 = 0.000001
PIXEL_AREA_MAX_CM2 = 100.0
RESULTS_TABLE_COLUMN_COUNT = 5
RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM = 10_000
DETAILS_BODY_MINIMUM_HEIGHT = 150
DETAILS_BODY_MAXIMUM_HEIGHT = 240
CURRENT_UI_LAYOUT_VERSION = 3


class SettingsService:
    """Validate persisted UI values before exposing them to widgets."""

    def __init__(self, settings: QSettings | None = None) -> None:
        self._settings = settings if settings is not None else QSettings()

    @property
    def settings(self) -> QSettings:
        return self._settings

    def main_window_geometry(self) -> QByteArray | None:
        return self._byte_array(MAIN_WINDOW_GEOMETRY_KEY)

    def set_main_window_geometry(self, value: QByteArray | bytes) -> None:
        self._set_byte_array(MAIN_WINDOW_GEOMETRY_KEY, value)

    def horizontal_splitter_state(self) -> QByteArray | None:
        return self._byte_array(HORIZONTAL_SPLITTER_STATE_KEY)

    def set_horizontal_splitter_state(self, value: QByteArray | bytes) -> None:
        self._set_byte_array(HORIZONTAL_SPLITTER_STATE_KEY, value)

    def detail_splitter_state(self) -> QByteArray | None:
        return self._byte_array(DETAIL_SPLITTER_STATE_KEY)

    def set_detail_splitter_state(self, value: QByteArray | bytes) -> None:
        self._set_byte_array(DETAIL_SPLITTER_STATE_KEY, value)

    def layout_version(self) -> int:
        stored = self._settings.value(UI_LAYOUT_VERSION_KEY, 0)
        if isinstance(stored, bool):
            return 0
        if not isinstance(stored, str | int | float):
            return 0
        try:
            version = int(stored)
        except TypeError, ValueError, OverflowError:
            return 0
        return max(0, version)

    def set_layout_version(self, version: int = CURRENT_UI_LAYOUT_VERSION) -> None:
        resolved = int(version)
        if resolved < 0:
            raise ValueError("Layout version cannot be negative")
        self._settings.setValue(UI_LAYOUT_VERSION_KEY, resolved)

    def details_expanded_preference(self) -> bool | None:
        if not self._settings.contains(DETAILS_EXPANDED_KEY):
            return None
        return self._optional_bool_value(DETAILS_EXPANDED_KEY)

    def set_details_expanded_preference(self, expanded: bool | None) -> None:
        if expanded is None:
            self._settings.remove(DETAILS_EXPANDED_KEY)
            return
        self._settings.setValue(DETAILS_EXPANDED_KEY, bool(expanded))

    def details_last_expanded_height(self) -> int | None:
        """Return only a practical persisted Details body height."""
        stored = self._settings.value(DETAILS_LAST_EXPANDED_HEIGHT_KEY)
        if isinstance(stored, bool):
            return None
        if isinstance(stored, int):
            parsed = stored
        elif isinstance(stored, float) and stored.is_integer():
            parsed = int(stored)
        elif isinstance(stored, str):
            try:
                parsed = int(stored.strip())
            except ValueError:
                return None
        else:
            return None
        if not DETAILS_BODY_MINIMUM_HEIGHT <= parsed <= DETAILS_BODY_MAXIMUM_HEIGHT:
            return None
        return parsed

    def set_details_last_expanded_height(self, height: int) -> None:
        """Persist one validated Details body height."""
        if isinstance(height, bool) or not isinstance(height, int):
            raise TypeError("Details expanded height must be an integer")
        if not DETAILS_BODY_MINIMUM_HEIGHT <= height <= DETAILS_BODY_MAXIMUM_HEIGHT:
            raise ValueError(
                "Details expanded height must be between "
                f"{DETAILS_BODY_MINIMUM_HEIGHT} and {DETAILS_BODY_MAXIMUM_HEIGHT}"
            )
        self._settings.setValue(DETAILS_LAST_EXPANDED_HEIGHT_KEY, height)

    def last_folder(self) -> Path | None:
        stored = self._settings.value(LAST_FOLDER_KEY)
        if not isinstance(stored, str) or not stored.strip():
            return None
        normalized = _normalized_unique_paths((stored,))
        return normalized[0] if normalized else None

    def set_last_folder(self, folder: str | Path | None) -> None:
        if folder is None:
            self._settings.remove(LAST_FOLDER_KEY)
            return
        normalized = _normalized_unique_paths((folder,))
        if not normalized:
            raise ValueError("Settings folder path is invalid")
        self._settings.setValue(LAST_FOLDER_KEY, str(normalized[0]))

    def pixel_area_cm2(self) -> float:
        value = self._settings.value(PIXEL_AREA_KEY)
        if isinstance(value, bool):
            return DEFAULT_PIXEL_AREA_CM2
        try:
            parsed = float(value)
        except TypeError, ValueError, OverflowError:
            return DEFAULT_PIXEL_AREA_CM2
        if not math.isfinite(parsed) or not PIXEL_AREA_MIN_CM2 <= parsed <= PIXEL_AREA_MAX_CM2:
            return DEFAULT_PIXEL_AREA_CM2
        return parsed

    def set_pixel_area_cm2(self, value: float) -> None:
        parsed = float(value)
        if not math.isfinite(parsed) or not PIXEL_AREA_MIN_CM2 <= parsed <= PIXEL_AREA_MAX_CM2:
            raise ValueError(
                f"Pixel area must be between {PIXEL_AREA_MIN_CM2} and " f"{PIXEL_AREA_MAX_CM2} cm2"
            )
        self._settings.setValue(PIXEL_AREA_KEY, parsed)

    def plot_export_directory(self) -> Path | None:
        stored = self._settings.value(PLOT_EXPORT_DIRECTORY_KEY)
        if not isinstance(stored, str) or not stored.strip():
            return None
        normalized = _normalized_unique_paths((stored,))
        return normalized[0] if normalized else None

    def set_plot_export_directory(self, folder: str | Path | None) -> None:
        if folder is None:
            self._settings.remove(PLOT_EXPORT_DIRECTORY_KEY)
            return
        normalized = _normalized_unique_paths((folder,))
        if not normalized:
            raise ValueError("Settings export directory path is invalid")
        self._settings.setValue(PLOT_EXPORT_DIRECTORY_KEY, str(normalized[0]))

    def quick_access_custom_paths(self) -> tuple[Path, ...]:
        """Return saved Quick Access paths without discarding unavailable folders.

        A removable drive or network location can be absent for one session and
        useful again later. Values are normalized and de-duplicated, but their
        current existence is left for the UI model to report.
        """
        stored = self._settings.value(QUICK_ACCESS_CUSTOM_PATHS_KEY)
        if isinstance(stored, str):
            candidates: Iterable[object] = (stored,)
        elif isinstance(stored, list | tuple):
            candidates = stored
        else:
            return ()
        return _normalized_unique_paths(candidates)

    def set_quick_access_custom_paths(self, paths: Iterable[str | Path]) -> None:
        """Persist custom Quick Access paths in stable insertion order."""
        if isinstance(paths, str | Path):
            paths = (paths,)
        normalized = _normalized_unique_paths(paths)
        if normalized:
            self._settings.setValue(
                QUICK_ACCESS_CUSTOM_PATHS_KEY,
                [str(path) for path in normalized],
            )
        else:
            self._settings.remove(QUICK_ACCESS_CUSTOM_PATHS_KEY)

    def quick_access_paths(self) -> tuple[Path, ...]:
        """Compatibility-friendly shorthand for custom Quick Access paths."""
        return self.quick_access_custom_paths()

    def set_quick_access_paths(self, paths: Iterable[str | Path]) -> None:
        """Compatibility-friendly shorthand for custom Quick Access paths."""
        self.set_quick_access_custom_paths(paths)

    def plot_options(self) -> PlotOptions:
        """Return independently validated plot preferences with safe field defaults."""
        defaults = DEFAULT_PLOT_OPTIONS
        return PlotOptions(
            show_voc_marker=self._bool_value(
                PLOT_SHOW_VOC_MARKER_KEY,
                defaults.show_voc_marker,
            ),
            show_jsc_marker=self._bool_value(
                PLOT_SHOW_JSC_MARKER_KEY,
                defaults.show_jsc_marker,
            ),
            show_mpp_marker=self._bool_value(
                PLOT_SHOW_MPP_MARKER_KEY,
                defaults.show_mpp_marker,
            ),
            show_pmax_area=self._bool_value(
                PLOT_SHOW_PMAX_AREA_KEY,
                defaults.show_pmax_area,
            ),
            show_ideal_rectangle=self._bool_value(
                PLOT_SHOW_IDEAL_RECTANGLE_KEY,
                defaults.show_ideal_rectangle,
            ),
            show_legend=self._bool_value(PLOT_SHOW_LEGEND_KEY, defaults.show_legend),
            show_grid=self._bool_value(PLOT_SHOW_GRID_KEY, defaults.show_grid),
            show_metrics_box=self._bool_value(
                PLOT_SHOW_METRICS_BOX_KEY,
                defaults.show_metrics_box,
            ),
            show_metric_voc=self._bool_value(
                PLOT_SHOW_METRIC_VOC_KEY,
                defaults.show_metric_voc,
            ),
            show_metric_jsc=self._bool_value(
                PLOT_SHOW_METRIC_JSC_KEY,
                defaults.show_metric_jsc,
            ),
            show_metric_ff=self._bool_value(
                PLOT_SHOW_METRIC_FF_KEY,
                defaults.show_metric_ff,
            ),
            show_metric_pce=self._bool_value(
                PLOT_SHOW_METRIC_PCE_KEY,
                defaults.show_metric_pce,
            ),
            transparent_background=self._bool_value(
                PLOT_TRANSPARENT_BACKGROUND_KEY,
                defaults.transparent_background,
            ),
        )

    def set_plot_options(self, options: PlotOptions) -> None:
        """Persist every plot preference independently."""
        if not isinstance(options, PlotOptions):
            raise TypeError("Plot settings require a PlotOptions value")
        values = (
            (PLOT_SHOW_VOC_MARKER_KEY, options.show_voc_marker),
            (PLOT_SHOW_JSC_MARKER_KEY, options.show_jsc_marker),
            (PLOT_SHOW_MPP_MARKER_KEY, options.show_mpp_marker),
            (PLOT_SHOW_PMAX_AREA_KEY, options.show_pmax_area),
            (PLOT_SHOW_IDEAL_RECTANGLE_KEY, options.show_ideal_rectangle),
            (PLOT_SHOW_LEGEND_KEY, options.show_legend),
            (PLOT_SHOW_GRID_KEY, options.show_grid),
            (PLOT_SHOW_METRICS_BOX_KEY, options.show_metrics_box),
            (PLOT_SHOW_METRIC_VOC_KEY, options.show_metric_voc),
            (PLOT_SHOW_METRIC_JSC_KEY, options.show_metric_jsc),
            (PLOT_SHOW_METRIC_FF_KEY, options.show_metric_ff),
            (PLOT_SHOW_METRIC_PCE_KEY, options.show_metric_pce),
            (PLOT_TRANSPARENT_BACKGROUND_KEY, options.transparent_background),
        )
        for key, value in values:
            self._settings.setValue(key, value)

    def plot_limits(self) -> PlotLimits:
        """Return validated display limits, safely defaulting to automatic mode."""
        if self._bool_value(PLOT_LIMITS_AUTO_KEY, True):
            return PlotLimits.auto_limits()
        manual = self.last_manual_plot_limits()
        return manual if manual is not None else PlotLimits.auto_limits()

    def last_manual_plot_limits(self) -> PlotLimits | None:
        """Return the last valid manual bounds regardless of the active mode."""
        values = (
            self._finite_float_value(PLOT_LIMITS_X_MIN_KEY),
            self._finite_float_value(PLOT_LIMITS_X_MAX_KEY),
            self._finite_float_value(PLOT_LIMITS_Y_MIN_KEY),
            self._finite_float_value(PLOT_LIMITS_Y_MAX_KEY),
        )
        if any(value is None for value in values):
            return None
        x_min, x_max, y_min, y_max = values
        if x_min is None or x_max is None or y_min is None or y_max is None:
            return None
        try:
            return PlotLimits.manual(x_min, x_max, y_min, y_max)
        except ValueError:
            return None

    def set_plot_limits(self, plot_limits: PlotLimits) -> None:
        """Persist the mode and retain the last validated manual values."""
        if not isinstance(plot_limits, PlotLimits):
            raise TypeError("Plot limits settings require a PlotLimits value")
        self._settings.setValue(PLOT_LIMITS_AUTO_KEY, plot_limits.auto)
        if plot_limits.auto:
            return
        effective = plot_limits.to_effective()
        if effective is None:  # guarded by PlotLimits validation
            return
        for key, value in (
            (PLOT_LIMITS_X_MIN_KEY, effective.x_min),
            (PLOT_LIMITS_X_MAX_KEY, effective.x_max),
            (PLOT_LIMITS_Y_MIN_KEY, effective.y_min),
            (PLOT_LIMITS_Y_MAX_KEY, effective.y_max),
        ):
            self._settings.setValue(key, value)

    def table_column_widths(self) -> tuple[int, ...] | None:
        stored = self._settings.value(TABLE_COLUMN_WIDTHS_KEY)
        if not isinstance(stored, list | tuple) or len(stored) != RESULTS_TABLE_COLUMN_COUNT:
            return None
        widths: list[int] = []
        for value in stored:
            if isinstance(value, bool):
                return None
            try:
                width = int(value)
            except TypeError, ValueError, OverflowError:
                return None
            if width <= 0 or width > RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM:
                return None
            widths.append(width)
        return tuple(widths)

    def set_table_column_widths(self, widths: Iterable[int]) -> None:
        values = tuple(int(width) for width in widths)
        if len(values) != RESULTS_TABLE_COLUMN_COUNT or any(
            width <= 0 or width > RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM for width in values
        ):
            raise ValueError(
                f"Exactly {RESULTS_TABLE_COLUMN_COUNT} table widths between 1 and "
                f"{RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM} are required"
            )
        self._settings.setValue(TABLE_COLUMN_WIDTHS_KEY, list(values))

    def sync(self) -> None:
        self._settings.sync()

    def _byte_array(self, key: str) -> QByteArray | None:
        stored = self._settings.value(key)
        if isinstance(stored, QByteArray):
            return QByteArray(stored)
        if isinstance(stored, bytes | bytearray):
            return QByteArray(bytes(stored))
        return None

    def _set_byte_array(self, key: str, value: QByteArray | bytes) -> None:
        if isinstance(value, QByteArray):
            stored = QByteArray(value)
        elif isinstance(value, bytes):
            stored = QByteArray(value)
        else:
            raise TypeError("Qt state must be a QByteArray or bytes")
        self._settings.setValue(key, stored)

    def _bool_value(self, key: str, default: bool) -> bool:
        stored = self._settings.value(key)
        if isinstance(stored, bool):
            return stored
        if isinstance(stored, int) and stored in {0, 1}:
            return bool(stored)
        if isinstance(stored, str):
            normalized = stored.strip().casefold()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
        return default

    def _optional_bool_value(self, key: str) -> bool | None:
        stored = self._settings.value(key)
        if isinstance(stored, bool):
            return stored
        if isinstance(stored, int) and stored in {0, 1}:
            return bool(stored)
        if isinstance(stored, str):
            normalized = stored.strip().casefold()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
        return None

    def _finite_float_value(self, key: str) -> float | None:
        stored = self._settings.value(key)
        if isinstance(stored, bool):
            return None
        try:
            parsed = float(stored)
        except TypeError, ValueError, OverflowError:
            return None
        return parsed if math.isfinite(parsed) else None


def _normalized_unique_paths(values: Iterable[object]) -> tuple[Path, ...]:
    """Normalize path-like settings values without querying the filesystem."""
    normalized: list[Path] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str | Path):
            continue
        if isinstance(value, str) and not value.strip():
            continue
        try:
            path = Path(os.path.normpath(os.path.abspath(os.path.expanduser(os.fspath(value)))))
        except OSError, TypeError, ValueError:
            continue
        key = os.path.normcase(str(path))
        if os.name == "nt":
            key = key.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(path)
    return tuple(normalized)
