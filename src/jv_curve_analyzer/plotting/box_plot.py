"""Publication figures built from the same per-group summaries as the tables."""

from __future__ import annotations

import hashlib
import math
import unicodedata
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from matplotlib import font_manager
from matplotlib.axes import Axes
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import AutoMinorLocator, MaxNLocator, MultipleLocator

from jv_curve_analyzer.core.box import METRICS, BoxProject, Stats, summarize
from jv_curve_analyzer.core.box_style import COLORS, MAX_INTERVALS, normalize_style

MAX_PNG_PIXELS = 80_000_000
TITLES = {
    "voc": "Open-circuit voltage",
    "jsc": "Short-circuit current density",
    "ff": "Fill factor",
    "pce": "Power conversion efficiency",
}
Y_LABELS = {"voc": "Voc (V)", "jsc": "Jsc (mA cm⁻²)", "ff": "FF (%)", "pce": "PCE (%)"}
_FONTS = {entry.name for entry in font_manager.fontManager.ttflist}
_CJK = next(
    (f for f in ("Microsoft YaHei", "Noto Sans CJK SC", "SimHei", "SimSun") if f in _FONTS),
    None,
)


@dataclass(frozen=True, slots=True)
class Dot:
    """A visible measurement, with its source kept out of exported artwork."""

    path: Path
    x: float
    y: float
    outlier: bool


@dataclass(frozen=True, slots=True)
class Distribution:
    name: str
    color: str
    position: int
    stats: Stats | None
    dots: tuple[Dot, ...]


@dataclass(frozen=True, slots=True)
class Panel:
    metric: str
    groups: tuple[Distribution, ...]


def _offset(path: Path) -> float:
    """A stable per-file coordinate, independent of order, filtering and Python's hash seed."""
    digest = hashlib.blake2s(str(path).encode("utf-8", "surrogatepass"), digest_size=8).digest()
    return int.from_bytes(digest) / 2**63 - 1.0


def _distributions(
    project: BoxProject, metric: str, style: dict[str, Any], offsets: dict[Path, float]
) -> tuple[Distribution, ...]:
    result: list[Distribution] = []
    for index, group in enumerate(project.groups, start=1):
        entries = project.values(group.name, metric, style["ff_percent"])
        stats = summarize([v for _, v in entries], style["whisker"])
        outliers = set(stats.outliers) if stats else set()
        dots: list[Dot] = []
        for path, value in entries:
            highlighted = bool(style["show_outliers"] and value in outliers)
            if not (style["show_points"] or highlighted):
                continue
            if path not in offsets:
                offsets[path] = _offset(path) * style["jitter"]
            dots.append(Dot(path, index + offsets[path], value, highlighted))
        result.append(Distribution(group.name, group.color, index, stats, tuple(dots)))
    return tuple(result)


def _paint(key: str, group: Distribution, style: dict[str, Any]) -> str:
    color = str(style[key])
    return group.color if color == "group" else color


def _draw_boxes(ax: Axes, panel: Panel, style: dict[str, Any]) -> None:
    # Bypass Matplotlib's sample statistics. Percentile whiskers, SD/SE and
    # singleton handling must agree exactly with the numerical summary.
    rows: list[dict[str, Any]] = []
    groups: list[Distribution] = []
    for group in panel.groups:
        s = group.stats
        if s is None:
            continue
        rows.append(dict(q1=s.q1, q3=s.q3, med=s.median, mean=s.mean, whislo=s.low, whishi=s.high))
        groups.append(group)
    if not rows:
        ax.text(
            0.5,
            0.5,
            "No included values",
            ha="center",
            va="center",
            transform=ax.transAxes,
            color=style["text_color"],
            fontsize=style["tick_size"],
        )
        return
    whiskers = {
        "color": style["edge_color"],
        "linewidth": style["whisker_linewidth"],
        "visible": style["show_whiskers"],
    }
    artists = ax.bxp(
        rows,
        positions=[g.position for g in groups],
        widths=style["box_width"],
        capwidths=style["cap_width"],
        patch_artist=True,
        manage_ticks=False,
        showbox=style["show_box"],
        showcaps=style["show_caps"] and style["show_whiskers"],
        showmeans=False,
        showfliers=False,
        boxprops={"edgecolor": style["edge_color"], "linewidth": style["box_linewidth"]},
        medianprops={
            "color": style["median_color"],
            "linewidth": style["median_linewidth"],
            "linestyle": style["median_style"],
            "visible": style["show_median"],
        },
        capprops=whiskers,
        whiskerprops=whiskers,
    )
    for box, group in zip(artists["boxes"], groups, strict=False):
        box.set_facecolor(to_rgba(_paint("box_color", group, style), style["box_alpha"]))
        box.set_gid(f"box-{panel.metric}-{group.position}")
    for outlier, kind in ((False, "point"), (True, "outlier")):
        samples = [(d, g) for g in groups for d in g.dots if d.outlier == outlier]
        if samples:
            dots = ax.scatter(
                [d.x for d, _ in samples],
                [d.y for d, _ in samples],
                s=style[f"{kind}_size"] ** 2,
                marker=style[f"{kind}_marker"],
                c=[_paint(f"{kind}_color", g, style) for _, g in samples],
                linewidths=0.8,
                alpha=style["point_alpha"],
                zorder=3,
            )
            dots.set_gid(f"{kind}s-{panel.metric}")
    if style["show_mean"]:
        means = ax.scatter(
            [g.position for g in groups],
            [row["mean"] for row in rows],
            marker=style["mean_marker"],
            s=style["mean_size"] ** 2,
            c=[_paint("mean_color", g, style) for g in groups],
            edgecolors=None if style["mean_marker"] in ("x", "+") else style["edge_color"],
            linewidths=1.1,
            zorder=4,
        )
        means.set_gid(f"means-{panel.metric}")
    if style["show_minmax"]:
        ax.plot(
            [g.position for g in groups for _ in range(2)],
            [v for g in groups if g.stats for v in (g.stats.minimum, g.stats.maximum)],
            linestyle="none",
            marker="_",
            markersize=9,
            markeredgewidth=1.4,
            color=style["edge_color"],
            zorder=4,
            gid=f"extrema-{panel.metric}",
        )


def _limits(ax: Axes, panel: Panel, style: dict[str, Any]) -> None:
    cfg = style["axes"][panel.metric]
    stats = [g.stats for g in panel.groups if g.stats is not None]
    low = min((min(s.low, s.minimum) for s in stats), default=0.0)
    high = max((max(s.high, s.maximum) for s in stats), default=1.0)
    span = high - low or max(0.1, abs(low) * 0.35)
    padding = span * (0.20 if style["show_values"] else 0.11)
    lo = low - padding if cfg["min"] is None else cfg["min"]
    hi = high + padding if cfg["max"] is None else cfg["max"]
    # A one-sided manual limit may lie outside all current data after filtering.
    if lo >= hi:
        if cfg["max"] is None:
            hi = lo + span
        else:
            lo = hi - span
    ax.set_ylim(lo, hi)
    step = cfg["tick"]
    minor = int(cfg["minor"]) if style["show_minor_ticks"] else 0
    # Never let an old step allocate millions of tick artists after switching
    # datasets, units, or axes. Fall back to a bounded automatic locator.
    # Matplotlib may expand near-identical manual bounds. Use the effective
    # span, not the pre-expansion request, when budgeting tick locations.
    lo, hi = ax.get_ylim()
    if step and step > 0 and (float(hi) - float(lo)) / step <= MAX_INTERVALS:
        ax.yaxis.set_major_locator(MultipleLocator(step))
        intervals = max(1, math.ceil((hi - lo) / step))
        minor = min(minor, MAX_INTERVALS // intervals)
    else:
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5, min_n_ticks=2))
    if minor >= 2:
        ax.yaxis.set_minor_locator(AutoMinorLocator(minor))


def _value_labels(ax: Axes, panel: Panel, style: dict[str, Any], font: dict[str, Any]) -> None:
    for group in panel.groups:
        s = group.stats
        if s is None:
            continue
        labels: list[tuple[float, int, int, str, str]] = []
        if style["show_minmax"]:
            labels.append((s.maximum, 0, 4, "center", "bottom"))
            if s.maximum != s.minimum:
                labels.append((s.minimum, 0, -4, "center", "top"))
        if style["show_mean"]:
            labels.append((s.mean, 6, 0, "left", "center"))
        if style["show_median"] and (s.median != s.mean or not style["show_mean"]):
            labels.append((s.median, -6, 0, "right", "center"))
        for value, dx, dy, ha, va in labels:
            ax.annotate(
                f"{value:.4g}",
                (group.position, value),
                xytext=(dx, dy),
                textcoords="offset points",
                ha=ha,
                va=va,
                fontsize=max(5.0, style["tick_size"] - 1),
                bbox=(
                    None
                    if style["transparent"]
                    else dict(
                        facecolor=style["background_color"], edgecolor="none", pad=0.4, alpha=0.9
                    )
                ),
                zorder=5,
                **font,
            )


def _format_panel(ax: Axes, panel: Panel, style: dict[str, Any], font: dict[str, Any]) -> None:
    cfg = style["axes"][panel.metric]
    title = (cfg["title"] or TITLES[panel.metric]) if style["show_title"] else ""
    if style["show_panel_letters"]:
        letter = chr(ord("a") + METRICS.index(panel.metric))
        title = f"({letter})  {title}".rstrip()
    title_font = {**font, "fontweight": "bold"} if style["bold_titles"] else font
    ax.set_title(title, fontsize=style["title_size"], **title_font)
    if style["show_axis_names"]:
        ylabel = (
            "FF" if panel.metric == "ff" and not style["ff_percent"] else Y_LABELS[panel.metric]
        )
        ax.set_ylabel(cfg["ylabel"] or ylabel, fontsize=style["label_size"], **font)
        ax.set_xlabel(style["xlabel"], fontsize=style["label_size"], **font)
    labels = []
    for g in panel.groups:
        parts = [g.name] if style["show_labels"] else []
        if style["show_n"]:
            parts.append(f"n = {g.stats.n if g.stats else 0}")
        labels.append("\n".join(parts))
    ax.set_xticks(
        [g.position for g in panel.groups],
        labels,
        rotation=style["rotation"],
        ha="right" if style["rotation"] > 0 else "left" if style["rotation"] < 0 else "center",
        **font,
    )
    ax.set_xlim(0.5, max(1, len(panel.groups)) + 0.5)
    _limits(ax, panel, style)
    ax.tick_params(
        axis="both",
        which="both",
        labelsize=style["tick_size"],
        colors=style["text_color"],
        direction=style["tick_direction"],
        width=style["axis_width"],
    )
    ax.tick_params(which="major", bottom=style["show_ticks"], left=style["show_ticks"])
    ax.tick_params(which="minor", left=style["show_minor_ticks"])
    for tick in [*ax.get_yticklabels(), ax.yaxis.get_offset_text()]:
        tick.update(font)
    for spine in ax.spines.values():
        spine.set_linewidth(style["axis_width"])
        spine.set_color(style["text_color"])
    ax.set_axisbelow(True)
    ax.grid(False)
    if style["show_grid"] or style["vertical_grid"]:
        ax.grid(
            True,
            axis=(
                "both"
                if style["show_grid"] and style["vertical_grid"]
                else "x" if style["vertical_grid"] else "y"
            ),
            color=style["grid_color"],
            alpha=style["grid_alpha"],
            linewidth=style["grid_width"],
            linestyle=style["grid_style"],
        )
    if style["show_values"]:
        _value_labels(ax, panel, style, font)


def render_box(
    figure: Figure, project: BoxProject, settings: dict[str, Any], metric: str | None = None
) -> dict[Axes, Panel]:
    """Render a fresh figure and return the hit map for this exact presentation."""
    if metric is not None and metric not in METRICS:
        raise ValueError(f"Unknown box-plot metric: {metric}")
    style = normalize_style(settings)
    r, g, b, _ = to_rgba(style["background_color"])
    if not style["transparent"] and 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.40:
        # Preserve explicitly chosen colors while keeping the default ink readable.
        for key in ("text_color", "edge_color", "median_color"):
            if style[key] == COLORS[key]:
                style[key] = "#E8EEF5"
    figure.clear()
    figure.set_layout_engine("none")
    backdrop = "none" if style["transparent"] else style["background_color"]
    figure.set_facecolor(backdrop)
    families = [style["font_family"], "DejaVu Sans"]
    if _CJK:
        families.append(_CJK)
    font = dict(
        fontfamily=families,
        color=style["text_color"],
        parse_math=False,
        usetex=False,
        fontweight="bold" if style["bold"] else "normal",
        fontstyle="italic" if style["italic"] else "normal",
    )
    panels: dict[Axes, Panel] = {}
    offsets: dict[Path, float] = {}
    columns = 2 if metric is None else 1
    for i, key in enumerate(METRICS if metric is None else (metric,), start=1):
        ax = figure.add_subplot(columns, columns, i, facecolor=backdrop)
        panel = Panel(key, _distributions(project, key, style, offsets))
        panels[ax] = panel
        _draw_boxes(ax, panel, style)
        _format_panel(ax, panel, style, font)
    if style["main_title"]:
        title_font = {**font, "fontweight": "bold"} if style["bold_titles"] else font
        figure.suptitle(style["main_title"], fontsize=style["font_size"] + 2, **title_font)
    fit_box_layout(figure, panels, style)
    return panels


def fit_box_layout(figure: Figure, panels: dict[Axes, Panel], style: dict[str, Any]) -> None:
    """Resize existing artists in points. No data or statistics are read on resize."""
    if not panels:
        return
    width = max(1.0, figure.get_figwidth() * 72)
    height = max(1.0, figure.get_figheight() * 72)
    overview = len(panels) > 1
    scale = min(
        1.0,
        max(0.5, min(width / 600, height / 430) if overview else min(width / 375, height / 260)),
    )
    tick_size = style["tick_size"] * scale
    title_size = style["title_size"] * scale
    label_size = style["label_size"] * scale
    legend_size = style["font_size"] * scale
    groups = next(iter(panels.values())).groups
    columns = 2 if overview else 1
    panel_width = (
        width
        * (1 - style["margin_left"] - style["margin_right"])
        / (columns + (columns - 1) * style["wspace"])
    )
    longest = max(
        (
            sum(1.05 if unicodedata.east_asian_width(c) in "WF" else 0.67 for c in g.name)
            for g in groups
        ),
        default=1.0,
    )
    rotation = abs(math.radians(style["rotation"]))
    group_size = tick_size
    if style["show_labels"] and groups:
        unit_width = longest * math.cos(rotation) + 1.3 * math.sin(rotation)
        group_size = max(tick_size * 0.50, min(tick_size, panel_width / len(groups) / unit_width))
    for ax in panels:
        ax.title.set_fontsize(title_size)
        ax.xaxis.label.set_fontsize(label_size)
        ax.yaxis.label.set_fontsize(label_size)
        ax.yaxis.get_offset_text().set_fontsize(tick_size)
        ax.tick_params(axis="x", labelsize=group_size, pad=3 * scale)
        ax.tick_params(axis="y", labelsize=tick_size, pad=3 * scale)
        for value in ax.texts:
            value.set_fontsize(
                max(4, min(tick_size - scale, panel_width / max(1, len(groups)) / 8))
            )
    for heading in figure.texts:
        heading.set_fontsize(legend_size + 2 * scale)
    # Reserve real vertical space for the independent legend and axis names.
    # This keeps the same padding in PNG and SVG without cropping on export.
    for existing in list(figure.legends):
        existing.remove()
    legend_space = 0.0
    if style["show_legend"] and groups:
        handles = [
            Patch(
                facecolor=to_rgba(_paint("box_color", g, style), style["box_alpha"]),
                edgecolor=style["edge_color"],
            )
            for g in groups
        ]
        ncols = min(len(groups), max(1, int(width / ((longest + 5) * legend_size))))
        legend = figure.legend(
            handles,
            [g.name for g in groups],
            loc="lower center",
            frameon=False,
            ncols=ncols,
            fontsize=legend_size,
        )
        # Tick fonts include the Unicode fallback even when axis names are hidden.
        sample_label = next(iter(panels)).yaxis.get_offset_text()
        for text in legend.get_texts():
            text.set_parse_math(False)
            text.set_usetex(False)
            text.set_color(next(iter(panels)).spines["left"].get_edgecolor())
            text.set_fontfamily(sample_label.get_fontfamily())
            text.set_fontweight(sample_label.get_fontweight())
            text.set_fontstyle(sample_label.get_fontstyle())
        legend_space = (1.6 * math.ceil(len(groups) / ncols) + 1.1) * legend_size
    rows = int(style["show_labels"]) + int(style["show_n"])
    below = group_size * (rows * 1.32 * math.cos(rotation) + longest * math.sin(rotation))
    below += 9 + (label_size * 1.6 + 2 if style["xlabel"] and style["show_axis_names"] else 0)
    above = title_size * 1.3 + 7 if style["show_title"] or style["show_panel_letters"] else 5
    top = max(
        style["margin_top"],
        min(0.42, (above + (2.3 * legend_size if figure.texts else 0)) / height),
    )
    bottom = max(style["margin_bottom"], min(0.45, (below + legend_space + 4) / height))
    spacing = style["hspace"]
    if overview:
        gap = min(0.45, (below + above + 5) / ((1 - top - bottom) * height))
        spacing = max(spacing, 2 * gap / (1 - gap))
    figure.subplots_adjust(
        left=style["margin_left"],
        right=1 - style["margin_right"],
        bottom=bottom,
        top=1 - top,
        wspace=style["wspace"],
        hspace=spacing,
    )


def export_box(
    project: BoxProject,
    settings: dict[str, Any],
    metric: str | None,
    fmt: str,
    dpi: int,
    size: tuple[float, float],
) -> bytes:
    """Render independent full-canvas PNG or SVG bytes, without touching live artists."""
    if fmt not in ("png", "svg"):
        raise ValueError("Box plots support PNG or SVG")
    if not all(math.isfinite(n) and n > 0 for n in (*size, dpi)):
        raise ValueError("Box plot dimensions and DPI must be positive and finite")
    if fmt == "png" and (size[0] * dpi) * (size[1] * dpi) > MAX_PNG_PIXELS:
        raise ValueError("Please reduce PNG size or resolution to at most 80 megapixels")
    figure = Figure(figsize=size, dpi=100, layout=None)
    try:
        render_box(figure, project, settings, metric)
        with BytesIO() as output:
            figure.savefig(
                output,
                format=fmt,
                dpi=dpi,
                facecolor=figure.get_facecolor(),
                transparent=settings.get("transparent") is True,
                edgecolor="none",
                bbox_inches=figure.bbox_inches.frozen(),
                pad_inches=0,
                **({"pil_kwargs": {"compress_level": 1}} if fmt == "png" else {}),
            )
            return output.getvalue()
    finally:
        figure.clear()
