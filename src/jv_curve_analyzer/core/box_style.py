"""Validated, presentation-only values shared by box plot projects, templates and rendering."""

from __future__ import annotations

import math
import re
from typing import Any

METRICS = ("voc", "jsc", "ff", "pce")
WHISKERS = ("iqr", "minmax", "p5", "p10", "sd", "se")
MARKERS = ("o", "s", "^", "D", "v", "+", "x", "*")
LINES = ("-", "--", ":", "-.")
FONTS = (
    "DejaVu Sans",
    "DejaVu Serif",
    "DejaVu Sans Mono",
    "Arial",
    "Calibri",
    "Cambria",
    "Segoe UI",
    "Times New Roman",
)
CHOICES = {
    "title_style": ("short", "full"),
    "whisker": WHISKERS,
    "font_family": FONTS,
    "point_marker": MARKERS,
    "mean_marker": ("D", *[code for code in MARKERS if code != "D"]),
    "outlier_marker": ("x", *[code for code in MARKERS if code != "x"]),
    "median_style": LINES,
    "grid_style": ("--", "-", ":", "-."),
    "tick_direction": ("out", "in", "inout"),
}
FLAGS = {
    "ff_percent": True,
    "transparent": False,
    "show_title": True,
    "show_axis_names": True,
    "show_panel_letters": False,
    "show_ticks": True,
    "show_minor_ticks": False,
    "show_labels": True,
    "show_legend": False,
    "show_points": True,
    "show_mean": True,
    "show_median": True,
    "show_minmax": False,
    "label_min": False,
    "label_max": False,
    "label_mean": False,
    "label_median": False,
    "label_q1": False,
    "label_q3": False,
    "show_outliers": True,
    "show_n": True,
    "show_grid": True,
    "vertical_grid": False,
    "show_box": True,
    "show_whiskers": True,
    "show_caps": True,
    "bold": False,
    "italic": False,
    "bold_titles": True,
}
# Default, minimum, maximum and keyboard step. Sizes and line widths are in points.
NUMBERS: dict[str, tuple[float, float, float, float]] = {
    "box_width": (0.56, 0.1, 0.95, 0.05),
    "box_alpha": (0.4, 0, 1, 0.05),
    "box_linewidth": (1.2, 0.1, 8, 0.1),
    "median_linewidth": (1.8, 0.1, 8, 0.1),
    "whisker_linewidth": (1, 0.1, 8, 0.1),
    "cap_width": (0.28, 0.01, 0.95, 0.05),
    "point_size": (4, 1, 16, 0.5),
    "point_alpha": (0.75, 0, 1, 0.05),
    "jitter": (0.14, 0, 0.4, 0.01),
    "mean_size": (6, 1, 24, 0.5),
    "outlier_size": (5, 1, 24, 0.5),
    "font_size": (10, 5, 48, 0.5),
    "title_size": (11, 5, 48, 0.5),
    "label_size": (10, 5, 48, 0.5),
    "tick_size": (9, 5, 48, 0.5),
    "rotation": (0, -90, 90, 5),
    "axis_width": (1, 0.1, 8, 0.1),
    "grid_width": (0.7, 0.1, 8, 0.1),
    "grid_alpha": (0.45, 0, 1, 0.05),
    "aspect": (0, 0, 4, 0.1),
    "margin_left": (0.10, 0, 0.42, 0.01),
    "margin_right": (0.04, 0, 0.42, 0.01),
    "margin_top": (0.10, 0, 0.42, 0.01),
    "margin_bottom": (0.10, 0, 0.42, 0.01),
    "wspace": (0.36, 0, 1.5, 0.02),
    "hspace": (0.45, 0, 1.5, 0.02),
}
COLORS = {
    "box_color": "group",
    "point_color": "group",
    "edge_color": "#344354",
    "median_color": "#1c2936",
    "mean_color": "#ffffff",
    "outlier_color": "#a83131",
    "grid_color": "#a8b4c2",
    "text_color": "#202b37",
    "background_color": "#ffffff",
}
AXIS_LIMIT = 1e12
MAX_INTERVALS = 200
TEXT_LIMIT = 120


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value[:TEXT_LIMIT] if c.isprintable()).strip()


def _number(value: object, lower: float, upper: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not lower <= value <= upper:
        return None
    return float(value)


def validated_axis(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a single metric in display units. Empty bounds select automatic limits."""
    lower = _number(data.get("min"), -AXIS_LIMIT, AXIS_LIMIT)
    upper = _number(data.get("max"), -AXIS_LIMIT, AXIS_LIMIT)
    tick = _number(data.get("tick"), 0, AXIS_LIMIT)
    if (data.get("min") is not None and lower is None) or (
        data.get("max") is not None and upper is None
    ):
        raise ValueError("Enter finite bounds between −1e12 and 1e12.")
    if data.get("tick") is not None and (tick is None or tick <= 0):
        raise ValueError("Enter a positive major step up to 1e12 or leave it blank.")
    if lower is not None and upper is not None:
        if lower >= upper or math.isclose(lower, upper, rel_tol=1e-13):
            raise ValueError("Maximum must be greater than minimum.")
        if tick is not None and (upper - lower) / tick > MAX_INTERVALS:
            raise ValueError(f"Choose a larger step for at most {MAX_INTERVALS} major intervals.")
    minor = data.get("minor", 2)
    return {
        "title": _text(data.get("title")),
        "ylabel": _text(data.get("ylabel")),
        "min": lower,
        "max": upper,
        "tick": tick,
        "minor": minor if type(minor) is int and 0 <= minor <= 10 else 2,
    }


def normalize_style(settings: dict[str, Any]) -> dict[str, Any]:
    """Copy known keys only. Untrusted project data cannot supply executable plot options."""
    raw = settings if isinstance(settings, dict) else {}
    style: dict[str, Any] = {key: _text(raw.get(key)) for key in ("main_title", "xlabel")}
    for key, default in FLAGS.items():
        flag = raw.get(key)
        style[key] = flag if isinstance(flag, bool) else default
    # v1.1 tied labels to the marker switches. Migrate once so editing a
    # marker later never changes which numerical annotations are requested.
    if raw.get("show_values") is True:
        for label, marker in (
            ("label_min", "show_minmax"),
            ("label_max", "show_minmax"),
            ("label_mean", "show_mean"),
            ("label_median", "show_median"),
        ):
            if label not in raw:
                style[label] = style[marker]
    decimals = raw.get("value_decimals")
    style["value_decimals"] = decimals if type(decimals) is int and 0 <= decimals <= 6 else -1
    for key, (initial, low, high, _) in NUMBERS.items():
        number = _number(raw.get(key), low, high)
        if key == "aspect" and number is not None and 0 < number < 0.3:
            number = None
        style[key] = initial if number is None else number
    for key, options in CHOICES.items():
        choice = raw.get(key)
        style[key] = choice if isinstance(choice, str) and choice in options else options[0]
    if "title_style" not in raw and type(raw.get("show_values")) is bool:
        style["title_style"] = "full"
    for key, color in COLORS.items():
        candidate = raw.get(key)
        style[key] = (
            candidate
            if isinstance(candidate, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", candidate)
            else color
        )
    source = raw.get("axes")
    axes = {}
    for metric in METRICS:
        axis = source.get(metric) if isinstance(source, dict) else None
        data = axis if isinstance(axis, dict) else {}
        try:
            axes[metric] = validated_axis(data)
        except ValueError:
            axes[metric] = validated_axis({**data, "min": None, "max": None, "tick": None})
    style["axes"] = axes
    return style
