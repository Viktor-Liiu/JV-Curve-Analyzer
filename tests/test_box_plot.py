"""Compare the rendered distributions, their source links and independent artwork."""

from io import BytesIO
from itertools import combinations, pairwise
from pathlib import Path
from xml.etree import ElementTree

import pytest
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.text import Annotation, Text
from PIL import Image
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QToolTip
from pytestqt.qtbot import QtBot

from jv_curve_analyzer.core.box import METRICS, WHISKERS, BoxProject, summarize
from jv_curve_analyzer.core.box_style import normalize_style
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, MetricResults
from jv_curve_analyzer.plotting.box_plot import export_box, fit_box_layout, render_box
from jv_curve_analyzer.ui.box_canvas import BoxCanvas


@pytest.fixture
def project(tmp_path: Path) -> BoxProject:
    data = BoxProject()
    for group, color in zip(
        ("Control", "Treatment A", "Treatment B", "Treatment C"),
        ("#337BAB", "#DA8051", "#249A86", "#8562AB"),
        strict=True,
    ):
        data.create_group(group, color)
    for index, voc in enumerate((0.72, 0.75, 0.77, 0.79, 1.23, 0.74)):
        path = tmp_path / f"Private file {index}.csv"
        record = AnalysisRecord(
            path,
            Path(path.name),
            path.name,
            0.049,
            AnalysisStatus.VALID,
            metrics=MetricResults(voc, 30, None if index == 4 else 0.75, 18, 0.6, 30, 18),
        )
        data.add([record])
        data.assign([path], "Control" if index < 5 else "Treatment A")
    return data


@pytest.mark.parametrize("method", WHISKERS)
def test_whiskers_match_table_and_real_extrema(project: BoxProject, method: str) -> None:
    fig = Figure()
    panels = render_box(
        fig, project, {"whisker": method, "show_minmax": True, "show_values": True}, "voc"
    )
    ax = fig.axes[0]
    group, single, empty, _ = panels[ax].groups
    stats = summarize([0.72, 0.75, 0.77, 0.79, 1.23], method)
    assert stats and group.stats == stats
    assert single.stats and single.stats.n == 1
    assert empty.stats is None
    assert ax.lines[0].get_ydata()[-1] == pytest.approx(stats.low)
    assert ax.lines[1].get_ydata()[-1] == pytest.approx(stats.high)
    extrema = next(line for line in ax.lines if line.get_gid() == "extrema-voc")
    assert tuple(extrema.get_ydata()) == (0.72, 1.23, 0.74, 0.74)
    assert {"Min 0.72", "Max 1.23", f"Mean {stats.mean:.4g}"} <= {
        " ".join(t.get_text().split()) for t in ax.texts
    }


def test_title_defaults_and_overrides_are_publication_text(
    project: BoxProject, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jv_curve_analyzer.i18n._language", "zh_CN")
    fig = Figure()
    render_box(fig, project, {})
    assert [ax.get_title() for ax in fig.axes] == ["Voc", "Jsc", "FF", "PCE"]
    render_box(
        fig,
        project,
        {"title_style": "full", "axes": {"jsc": {"title": "Batch A"}}},
    )
    assert [ax.get_title() for ax in fig.axes] == [
        "Open-circuit voltage",
        "Batch A",
        "Fill factor",
        "Power conversion efficiency",
    ]
    render_box(fig, project, {"show_values": False}, "voc")
    assert fig.axes[0].get_title() == "Open-circuit voltage"
    render_box(fig, project, {"show_title": False, "show_panel_letters": True}, "pce")
    assert fig.axes[0].get_title() == "(d)"


@pytest.mark.parametrize(
    ("key", "caption", "expected"),
    [
        ("min", "Min", "0.720"),
        ("max", "Max", "1.230"),
        ("mean", "Mean", "0.852"),
        ("median", "Median", "0.770"),
        ("q1", "Q1", "0.750"),
        ("q3", "Q3", "0.790"),
    ],
)
def test_independent_annotations_without_markers(
    project: BoxProject, key: str, caption: str, expected: str
) -> None:
    fig = Figure()
    settings = {
        "show_mean": False,
        "show_minmax": False,
        "show_median": False,
        "show_box": False,
        "show_points": False,
        "show_outliers": False,
        "value_decimals": 3,
        f"label_{key}": True,
    }
    render_box(fig, project, settings, "voc")
    labels = fig.axes[0].texts
    assert len(labels) == 2
    assert labels[0].get_text().split() == [caption, expected]
    assert labels[1].get_text().split() == [caption, "0.740"]
    assert labels[0].get_gid() == f"label_{key}-voc-1"


def test_dense_equal_values_are_spaced_and_reflow_after_resize(project: BoxProject) -> None:
    style = normalize_style(
        {
            "label_min": True,
            "label_max": True,
            "label_q1": True,
            "label_q3": True,
            "label_median": True,
            "label_mean": True,
            "value_decimals": 3,
        }
    )
    fig = Figure(figsize=(8.61, 6.61), dpi=100)
    canvas = FigureCanvasAgg(fig)
    panels = render_box(fig, project, style)
    for w, h in ((8.61, 6.61), (6, 4.3), (16, 10)):
        fig.set_size_inches(w, h)
        fit_box_layout(fig, panels, style)
        canvas.draw()
        for ax in fig.axes:
            assert len(ax.texts) == 12
            bounds = [Text.get_window_extent(t, canvas.get_renderer()) for t in ax.texts]
            assert all(not a.overlaps(b) for a, b in combinations(bounds, 2))
            assert all(b.ymin >= ax.bbox.ymin and b.ymax <= ax.bbox.ymax for b in bounds)
            assert all(b.xmin >= ax.bbox.xmin and b.xmax <= ax.bbox.xmax for b in bounds)
            assert all(isinstance(t, Annotation) and t.arrow_patch for t in ax.texts)
    assert all("\n" not in t.get_text() for t in fig.axes[0].texts)


def test_annotation_units_limits_and_vector_export(project: BoxProject) -> None:
    opts = {"label_mean": True, "value_decimals": 2, "ff_percent": False}
    fig = Figure()
    render_box(fig, project, opts, "ff")
    assert fig.axes[0].texts[0].get_text().split() == ["Mean", "0.75"]
    render_box(fig, project, {**opts, "ff_percent": True}, "ff")
    assert fig.axes[0].texts[0].get_text().split() == ["Mean", "75.00"]
    render_box(fig, project, {**opts, "axes": {"ff": {"min": 0, "max": 0.5}}}, "ff")
    assert not fig.axes[0].texts
    svg = export_box(project, opts, "ff", "svg", 300, (9, 6))
    assert b"label_mean-ff-1" in svg and b"0.75" in svg and b"<image" not in svg


def test_metric_counts_ff_units_and_stable_jitter(project: BoxProject) -> None:
    fig = Figure()
    panels = render_box(fig, project, {"show_panel_letters": True})
    assert tuple(p.metric for p in panels.values()) == METRICS
    voc, _, ff, _ = fig.axes
    assert ff.get_title().startswith("(c)")
    assert voc.get_xticklabels()[0].get_text() == "Control\nn = 5"
    assert ff.get_xticklabels()[0].get_text() == "Control\nn = 4"
    assert ff.get_xticklabels()[2].get_text().endswith("n = 0")
    dots = panels[voc].groups[0].dots
    assert [d.y for d in panels[ff].groups[0].dots] == [75] * 4
    assert [d.x for d in panels[ff].groups[0].dots] == [d.x for d in dots[:4]]
    project.move_group("Control", 1)
    single = render_box(fig, project, {"ff_percent": False}, "ff")
    assert fig.axes[0].get_ylabel() == "FF"
    moved = single[fig.axes[0]].groups[1].dots
    assert [d.y for d in moved] == [0.75] * 4
    assert [d.x - 1 for d in moved] == pytest.approx([d.x for d in dots[:4]])
    panel = render_box(fig, project, {"show_points": False}, "voc")
    assert [d.path for d in panel[fig.axes[0]].groups[1].dots] == [dots[-1].path]


def test_bounded_manual_ticks_and_independent_minor_ticks(project: BoxProject) -> None:
    fig = Figure()
    axis = {"min": 0, "max": 2, "tick": 0.25, "minor": 2}
    render_box(
        fig, project, {"show_ticks": False, "show_minor_ticks": True, "axes": {"voc": axis}}, "voc"
    )
    ax = fig.axes[0]
    assert tuple(ax.get_ylim()) == (0, 2)
    assert ax.get_yticks()[1] - ax.get_yticks()[0] == pytest.approx(0.25)
    assert not ax.yaxis.get_major_ticks()[0].tick1line.get_visible()
    assert ax.yaxis.get_minor_ticks()[0].tick1line.get_visible()
    render_box(fig, project, {"axes": {"voc": {"min": 100, "tick": 1e-60}}}, "voc")
    lo, hi = fig.axes[0].get_ylim()
    assert lo == 100 < hi
    assert 2 <= len(fig.axes[0].get_yticks()) < 20


@pytest.mark.parametrize("size", [(6, 4.3), (8.61, 6.61), (13.5, 9)])
def test_preview_labels_do_not_overlap(project: BoxProject, size: tuple[float, float]) -> None:
    fig = Figure(figsize=size, dpi=100)
    canvas = FigureCanvasAgg(fig)
    render_box(fig, project, {"main_title": "Devices", "show_panel_letters": True})
    canvas.draw()
    for ax in fig.axes:
        labels = [t.get_window_extent(canvas.get_renderer()) for t in ax.get_xticklabels()]
        assert all(a.x1 < b.x0 for a, b in pairwise(labels))
        assert min(b.y0 for b in labels) > 0
        assert ax.yaxis.label.get_window_extent(canvas.get_renderer()).x0 > 0


def test_literal_text_vector_export_and_exact_png_without_preview_mutation(
    project: BoxProject,
) -> None:
    fig = Figure()
    render_box(fig, project, {"background_color": "#101010"})
    axes = list(fig.axes)
    assert axes[0].title.get_color() == "#E8EEF5"
    label = r"Sample $_{\badmath}$"
    project.edit_group("Control", label, "#337BAB")
    settings = {"main_title": label, "show_legend": True, "transparent": True}
    data = export_box(project, settings, "voc", "png", 600, (4, 3))
    with Image.open(BytesIO(data)) as image:
        assert image.size == (2400, 1800)
        assert image.info["dpi"] == pytest.approx((600, 600), abs=0.01)
        assert image.getpixel((0, 0))[-1] == 0
    svg = export_box(project, settings, "voc", "svg", 600, (4, 3))
    root = ElementTree.fromstring(svg)
    assert root.get("width") == "288pt" and root.get("height") == "216pt"
    assert b"<image" not in svg and b"Private file" not in svg
    assert label.encode() in svg
    assert fig.axes == axes


def test_reject_unbounded_exports(project: BoxProject) -> None:
    with pytest.raises(ValueError, match="megapixels"):
        export_box(project, {}, None, "png", 1200, (10, 10))
    with pytest.raises(ValueError, match="finite"):
        export_box(project, {}, None, "svg", 300, (float("nan"), 5))
    with pytest.raises(ValueError, match="PNG or SVG"):
        export_box(project, {}, None, "pdf", 300, (5, 5))


def test_legend_keeps_unicode_fonts_when_axis_names_are_hidden(project: BoxProject) -> None:
    project.edit_group("Control", "处理组 $A_B$", "#337BAB")
    fig = Figure()
    render_box(fig, project, {"show_axis_names": False, "show_legend": True}, "voc")
    legend = fig.legends[0].get_texts()[0]
    assert legend.get_text() == "处理组 $A_B$"
    assert not legend.get_parse_math()
    assert legend.get_fontfamily() == fig.axes[0].get_xticklabels()[0].get_fontfamily()


def test_qt_hit_map_uses_source_path_and_does_not_duplicate_signals(
    project: BoxProject, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = BoxCanvas()
    qtbot.addWidget(view)
    view.resize(850, 650)
    view.show()
    view.refresh(project, {})
    view.refresh(project, {})
    view.canvas.draw()
    selections: list[Path] = []
    menus: list[tuple[Path, QPoint]] = []
    zoom: list[str | None] = []
    tooltips: list[str] = []
    monkeypatch.setattr(QToolTip, "showText", lambda pos, text, widget: tooltips.append(text))
    view.point_clicked.connect(selections.append)
    view.point_menu.connect(lambda p, pos: menus.append((p, pos)))
    view.metric_changed.connect(zoom.append)

    def mouse(x: float, y: float, button: MouseButton | None = None, double: bool = False) -> None:
        name = "button_press_event" if button else "motion_notify_event"
        px, py = view.figure.axes[0].transData.transform((x, y))
        event = MouseEvent(name, view.canvas, px, py, button=button, dblclick=double)
        view.canvas.callbacks.process(name, event)

    source = view.panels[view.figure.axes[0]].groups[0].dots[-1]
    mouse(source.x, source.y)
    assert source.path.name in tooltips[-1] and "Pmax" in tooltips[-1]
    mouse(1, 1.1)
    assert "IQR" in tooltips[-1] and "Outliers 1" in tooltips[-1]
    mouse(source.x, source.y, MouseButton.LEFT)
    mouse(source.x, source.y, MouseButton.RIGHT)
    mouse(source.x, source.y, MouseButton.LEFT, True)
    assert selections == [source.path]
    assert len(menus) == 1 and menus[0][0] == source.path and isinstance(menus[0][1], QPoint)
    assert not zoom
    mouse(1, 1.1, MouseButton.LEFT, True)
    assert zoom == ["voc"]
    view.refresh(project, {"aspect": 1.5}, "voc")
    view.canvas.draw()
    assert view.canvas.width() / view.canvas.height() == pytest.approx(1.5, abs=0.01)
    mouse(1, 1.1, MouseButton.LEFT, True)
    assert zoom == ["voc", None]
