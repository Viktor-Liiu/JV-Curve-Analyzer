"""Box plot appearance and reusable styles. Edits never change analysis records."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from PySide6.QtCore import QSettings, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.box_style import (
    AXIS_LIMIT,
    CHOICES,
    COLORS,
    FLAGS,
    METRICS,
    NUMBERS,
    TEXT_LIMIT,
    normalize_style,
    validated_axis,
)
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.ui.widgets.no_wheel import (
    NoWheelComboBox,
    NoWheelDoubleSpinBox,
    NoWheelSpinBox,
)
from jv_curve_analyzer.ui.window_geometry import fit_window_to_available_screen

_TEMPLATE_KEY = "boxplots/style_templates_v1"
_BUILTINS: dict[str, dict[str, Any]] = {
    "Default": {},
    "Publication": {
        "font_family": "DejaVu Serif",
        "show_grid": False,
        "show_panel_letters": True,
        "tick_direction": "in",
        "show_minor_ticks": True,
        "point_size": 3.5,
        "box_alpha": 0.25,
        "axis_width": 0.9,
        "median_linewidth": 1.4,
    },
    "Presentation": {
        "font_size": 14,
        "title_size": 16,
        "tick_size": 12,
        "label_size": 14,
        "point_size": 6,
        "mean_size": 8,
        "box_alpha": 0.65,
        "median_linewidth": 2.5,
        "wspace": 0.44,
        "hspace": 0.55,
        "margin_left": 0.14,
        "margin_bottom": 0.14,
    },
    "Monochrome": {
        "point_color": "#333333",
        "box_color": "#bcbcbc",
        "edge_color": "#222222",
        "median_color": "#000000",
        "mean_color": "#ffffff",
        "outlier_color": "#333333",
        "text_color": "#111111",
        "grid_color": "#adadad",
        "box_alpha": 0.55,
    },
}
_METRIC_NAMES = {"voc": "Voc", "jsc": "Jsc", "ff": "FF", "pce": "PCE"}
_MOVABLE_COLORS = {"point_color", "box_color"}
_CHOICES = {
    "short": "Short names",
    "full": "Full names",
    "iqr": "1.5 × IQR",
    "minmax": "Minimum to maximum",
    "p5": "5th to 95th percentile",
    "p10": "10th to 90th percentile",
    "sd": "Mean ± SD",
    "se": "Mean ± SE",
    "o": "Circle",
    "s": "Square",
    "^": "Triangle up",
    "D": "Diamond",
    "v": "Triangle down",
    "+": "Plus",
    "x": "Cross",
    "*": "Star",
    "-": "Solid",
    "--": "Dashed",
    ":": "Dotted",
    "-.": "Dash-dot",
    "in": "Inward",
    "out": "Outward",
    "inout": "Both directions",
}


def _push(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setAutoDefault(False)
    return button


class _ColorField(QWidget):
    changed = Signal()

    def __init__(self, label: str, *, group: bool) -> None:
        super().__init__()
        self.button = _push("")
        self.button.setAccessibleName(label)
        self.button.clicked.connect(self._choose)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.button, 1)
        self.use_group = QCheckBox(tr("Group"))
        self.use_group.setToolTip(tr("Use the color assigned to each group"))
        self.use_group.setAccessibleName(tr("{label} from group").format(label=label))
        self.use_group.setVisible(group)
        self.use_group.toggled.connect(self.button.setDisabled)
        self.use_group.toggled.connect(lambda _: self.changed.emit())
        row.addWidget(self.use_group)

    def value(self) -> str:
        return "group" if self.use_group.isChecked() else self.button.text()

    def set_value(self, value: str) -> None:
        self.use_group.setChecked(value == "group")
        color = "#4477aa" if value == "group" else value
        icon = QPixmap(20, 16)
        icon.fill(QColor(color))
        self.button.setIcon(QIcon(icon))
        self.button.setText(color)

    def _choose(self) -> None:
        selected = QColorDialog.getColor(QColor(self.button.text()), self, tr("Select a color"))
        if selected.isValid():
            self.set_value(selected.name())
            self.changed.emit()


def _valid_name(name: str) -> bool:
    return (
        0 < len(name) <= 64
        and name.isprintable()
        and not any(c in name for c in "<>")
        and name.casefold() not in {preset.casefold() for preset in _BUILTINS}
    )


def _read_templates(settings: QSettings) -> dict[str, dict[str, Any]]:
    raw = settings.value(_TEMPLATE_KEY, "")
    if not isinstance(raw, str) or len(raw) > 1_000_000:
        return {}
    try:
        records = json.loads(raw)
    except ValueError, RecursionError:
        return {}
    if not isinstance(records, dict):
        return {}
    return {
        name: normalize_style(style)
        for name, style in list(records.items())[:100]
        if _valid_name(name) and name == name.strip() and isinstance(style, dict)
    }


class BoxSettingsDialog(QDialog):
    """Edit a copy of the style. The caller owns applying and reverting the preview."""

    preview_changed = Signal(object)

    def __init__(
        self, style: dict[str, Any], settings: QSettings, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Plot Settings"))
        self.setSizeGripEnabled(True)
        self._settings = settings
        self._original = normalize_style(style)
        self._templates = _read_templates(settings)
        self._updating = False
        self._percent = True
        self.controls: dict[str, QWidget] = {}
        self.axis_fields: dict[str, dict[str, QLineEdit]] = {}
        self.minors: dict[str, QSpinBox] = {}
        self._preview = QTimer(self)
        self._preview.setSingleShot(True)
        self._preview.setInterval(160)
        self._preview.timeout.connect(self._send_preview)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Style template")))
        self.templates = NoWheelComboBox()
        self.templates.setAccessibleName(tr("Style template"))
        self.templates.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        row.addWidget(self.templates, 1)
        self.load_button = _push(tr("Load"))
        self.save_button = _push(tr("Save As…"))
        self.delete_button = _push(tr("Delete"))
        for button in (self.load_button, self.save_button, self.delete_button):
            row.addWidget(button)
        self.load_button.clicked.connect(self._load)
        self.save_button.clicked.connect(self._save)
        self.delete_button.clicked.connect(self._delete)
        self.templates.currentIndexChanged.connect(self._selection_changed)
        self._refresh_templates()
        outer.addLayout(row)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self._axes_page()
        self._appearance_pages()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName(tr("Plot settings status"))
        outer.addWidget(self.status)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        revert = self.buttons.addButton(tr("Revert edits"), QDialogButtonBox.ButtonRole.ResetRole)
        revert.clicked.connect(lambda: self._populate(self._original))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        outer.addWidget(self.buttons)
        self._populate(self._original, preview=False)
        fit_window_to_available_screen(
            self, preferred_size=QSize(820, 710), minimum_size=QSize(500, 345)
        )

    def _page(self, title: str) -> QGridLayout:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        panel = QWidget()
        scroll.setWidget(panel)
        grid = QGridLayout(panel)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(10, 1)
        self.tabs.addTab(scroll, tr(title))
        return grid

    def _axes_page(self) -> None:
        grid = self._page("Axes")
        bar = QHBoxLayout()
        bar.addWidget(QLabel(tr("Fill factor")))
        self.ff_units = NoWheelComboBox()
        self.ff_units.addItem(tr("Percent (%)"), True)
        self.ff_units.addItem(tr("Fraction (0–1)"), False)
        self.ff_units.setAccessibleName(tr("Fill factor display units"))
        self.ff_units.currentIndexChanged.connect(self._switch_units)
        bar.addWidget(self.ff_units)
        bar.addStretch()
        grid.addLayout(bar, 0, 0, 1, 2)
        hint = QLabel(
            tr(
                "Leave a limit or major step blank for automatic scaling. "
                "FF limits and steps convert when you change units."
            )
        )
        hint.setWordWrap(True)
        grid.addWidget(hint, 1, 0, 1, 2)
        ranges = QGridLayout()
        captions = QGridLayout()
        for form, labels in (
            (ranges, ("Metric", "Minimum", "Maximum", "Major step", "Minor divisions")),
            (captions, ("Metric", "Panel title", "Y-axis label")),
        ):
            form.setVerticalSpacing(6)
            for column, label in enumerate(labels):
                form.addWidget(QLabel(tr(label)), 0, column)
                if column:
                    form.setColumnStretch(column, 1)
        for row, metric in enumerate(METRICS, 1):
            name = _METRIC_NAMES[metric]
            ranges.addWidget(QLabel(name), row, 0)
            captions.addWidget(QLabel(name), row, 0)
            self.axis_fields[metric] = {}
            captions_by_key = {
                "min": "Minimum",
                "max": "Maximum",
                "tick": "Major step",
                "title": "Panel title",
                "ylabel": "Y-axis label",
            }
            for column, (key, caption) in enumerate(captions_by_key.items()):
                edit = QLineEdit()
                edit.setObjectName(f"box_{metric}_{key}")
                edit.setAccessibleName(f"{name} {tr(caption)}")
                edit.setMaxLength(48 if column < 3 else TEXT_LIMIT)
                edit.setPlaceholderText(tr("Auto") if column < 3 else tr("Default"))
                edit.setMinimumWidth(72)
                edit.textChanged.connect(self._changed)
                self.axis_fields[metric][key] = edit
                if column < 3:
                    ranges.addWidget(edit, row, column + 1)
                else:
                    captions.addWidget(edit, row, column - 2)
            minor = NoWheelSpinBox()
            minor.setAccessibleName(f"{name} {tr('Minor divisions')}")
            minor.setRange(0, 10)
            minor.setSpecialValueText(tr("Off"))
            minor.valueChanged.connect(self._changed)
            self.minors[metric] = minor
            ranges.addWidget(minor, row, 4)
        grid.addLayout(ranges, 2, 0, 1, 2)
        grid.addLayout(captions, 3, 0, 1, 2)
        self._group(
            grid,
            4,
            0,
            "Ticks",
            (
                ("show_ticks", "Major ticks"),
                ("show_minor_ticks", "Minor ticks"),
                ("tick_direction", "Direction"),
            ),
        )
        self._group(
            grid,
            4,
            1,
            "Labels",
            (
                ("show_labels", "Group names"),
                ("show_axis_names", "Axis titles"),
                ("rotation", "Group rotation (°)"),
            ),
        )

    def _appearance_pages(self) -> None:
        grid = self._page("Boxes")
        self._group(
            grid,
            0,
            0,
            "Box",
            (
                ("show_box", "Show boxes"),
                ("box_width", "Width"),
                ("box_alpha", "Opacity"),
                ("box_color", "Fill color"),
                ("edge_color", "Border color"),
                ("box_linewidth", "Border width (pt)"),
            ),
        )
        self._group(
            grid,
            0,
            1,
            "Whiskers",
            (
                ("show_whiskers", "Show whiskers"),
                ("whisker", "Rule"),
                ("whisker_linewidth", "Line width (pt)"),
                ("show_caps", "Show end caps"),
                ("cap_width", "Cap width"),
                ("show_minmax", "Mark minimum and maximum"),
            ),
        )
        self._group(
            grid,
            1,
            0,
            "Median",
            (
                ("show_median", "Show median"),
                ("median_style", "Line style"),
                ("median_color", "Color"),
                ("median_linewidth", "Line width (pt)"),
            ),
        )
        self._group(
            grid,
            1,
            1,
            "Annotations",
            (
                ("show_n", "Sample counts"),
                ("show_legend", "Legend"),
            ),
        )
        grid = self._page("Values")
        self._group(
            grid,
            0,
            0,
            "Numeric labels",
            (
                ("label_max", "Maximum"),
                ("label_min", "Minimum"),
                ("label_mean", "Mean"),
                ("label_median", "Median"),
                ("label_q1", "First quartile (Q1)"),
                ("label_q3", "Third quartile (Q3)"),
            ),
        )
        self._group(grid, 0, 1, "Labels", (("value_decimals", "Decimal places"),))
        note = QLabel(tr("Numeric labels are independent of lines and markers."))
        note.setWordWrap(True)
        grid.addWidget(note, 1, 0, 1, 2)
        grid = self._page("Points")
        self._group(
            grid,
            0,
            0,
            "Measurements",
            (
                ("show_points", "Show individual points"),
                ("point_marker", "Shape"),
                ("point_size", "Diameter (pt)"),
                ("point_alpha", "Opacity"),
                ("jitter", "Jitter width"),
                ("point_color", "Color"),
            ),
        )
        self._group(
            grid,
            0,
            1,
            "Mean",
            (
                ("show_mean", "Show mean"),
                ("mean_marker", "Shape"),
                ("mean_size", "Size (pt)"),
                ("mean_color", "Color"),
            ),
        )
        self._group(
            grid,
            1,
            0,
            "Outliers",
            (
                ("show_outliers", "Mark outliers"),
                ("outlier_marker", "Shape"),
                ("outlier_size", "Size (pt)"),
                ("outlier_color", "Color"),
            ),
        )
        grid = self._page("Text")
        self._group(
            grid,
            0,
            0,
            "Figure captions",
            (
                ("main_title", "Main title"),
                ("xlabel", "X-axis label"),
                ("show_title", "Panel titles"),
                ("title_style", "Title style"),
                ("show_panel_letters", "Panel letters (a)–(d)"),
            ),
        )
        self._group(
            grid,
            0,
            1,
            "Typography",
            (
                ("font_family", "Font family"),
                ("text_color", "Text color"),
                ("bold", "Bold"),
                ("italic", "Italic"),
                ("bold_titles", "Emphasize titles"),
            ),
        )
        self._group(
            grid,
            1,
            0,
            "Text sizes",
            (
                ("font_size", "Base size (pt)"),
                ("title_size", "Panel titles (pt)"),
                ("label_size", "Axis labels (pt)"),
                ("tick_size", "Tick labels (pt)"),
            ),
        )
        grid = self._page("Layout")
        self._group(
            grid,
            0,
            0,
            "Canvas",
            (
                ("aspect", "Width / height"),
                ("transparent", "Transparent background"),
                ("background_color", "Background"),
                ("axis_width", "Axis width (pt)"),
            ),
        )
        self._group(
            grid,
            0,
            1,
            "Grid",
            (
                ("show_grid", "Horizontal lines"),
                ("vertical_grid", "Vertical lines"),
                ("grid_style", "Line style"),
                ("grid_color", "Color"),
                ("grid_width", "Line width (pt)"),
                ("grid_alpha", "Opacity"),
            ),
        )
        self._group(
            grid,
            1,
            0,
            "Margins · fraction of canvas",
            (
                ("margin_left", "Left"),
                ("margin_right", "Right"),
                ("margin_bottom", "Bottom"),
                ("margin_top", "Top"),
            ),
        )
        self._group(
            grid,
            1,
            1,
            "Panel spacing",
            (
                ("wspace", "Horizontal"),
                ("hspace", "Vertical"),
            ),
        )

    def _group(
        self,
        grid: QGridLayout,
        row: int,
        column: int,
        title: str,
        fields: tuple[tuple[str, str], ...],
    ) -> None:
        group = QGroupBox(tr(title))
        form = QFormLayout(group)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setVerticalSpacing(9)
        for key, source in fields:
            label = tr(source)
            editor = self._editor(key, label)
            editor.setObjectName("box_" + key)
            editor.setAccessibleName(f"{tr(title)} · {label}")
            self.controls[key] = editor
            if isinstance(editor, QCheckBox):
                form.addRow(editor)
            else:
                form.addRow(label, editor)
        grid.addWidget(group, row, column)

    def _editor(self, key: str, label: str) -> QWidget:
        if key == "value_decimals":
            precision = NoWheelSpinBox()
            precision.setRange(-1, 6)
            precision.setSpecialValueText(tr("Automatic"))
            precision.valueChanged.connect(self._changed)
            return precision
        if key in FLAGS:
            check = QCheckBox(label)
            check.toggled.connect(self._changed)
            return check
        if key in NUMBERS:
            _, lo, hi, step = NUMBERS[key]
            spin = NoWheelDoubleSpinBox()
            spin.setDecimals(3 if key in {"aspect", "jitter"} else 2)
            spin.setRange(lo, hi)
            spin.setSingleStep(step)
            spin.setKeyboardTracking(False)
            if key == "aspect":
                spin.setSpecialValueText(tr("Automatic"))
                spin.setToolTip(tr("Use 0 for automatic sizing or choose a ratio from 0.3 to 4."))
            spin.valueChanged.connect(self._changed)
            return spin
        if key in CHOICES:
            combo = NoWheelComboBox()
            for code in CHOICES[key]:
                combo.addItem(tr(_CHOICES[code]) if code in _CHOICES else code, code)
            combo.currentIndexChanged.connect(self._changed)
            return combo
        if key in COLORS:
            color = _ColorField(label, group=key in _MOVABLE_COLORS)
            color.changed.connect(self._changed)
            return color
        edit = QLineEdit()
        edit.setMaxLength(TEXT_LIMIT)
        edit.setPlaceholderText(tr("None"))
        edit.textChanged.connect(self._changed)
        return edit

    def _populate(self, values: dict[str, Any], *, preview: bool = True) -> None:
        style = normalize_style(values)
        self._updating = True
        self._precision: dict[str, tuple[float, float]] = {}
        try:
            self._percent = style["ff_percent"]
            self.ff_units.setCurrentIndex(0 if self._percent else 1)
            for key, widget in self.controls.items():
                value = style[key]
                if isinstance(widget, QCheckBox):
                    widget.setChecked(value)
                elif isinstance(widget, QSpinBox):
                    widget.setValue(value)
                elif isinstance(widget, QDoubleSpinBox):
                    widget.setValue(value)
                    self._precision[key] = (widget.value(), value)
                elif isinstance(widget, QComboBox):
                    widget.setCurrentIndex(widget.findData(value))
                elif isinstance(widget, _ColorField):
                    widget.set_value(value)
                elif isinstance(widget, QLineEdit):
                    widget.setText(value)
            for metric, fields in self.axis_fields.items():
                axis = style["axes"][metric]
                for key, field in fields.items():
                    item = axis[key]
                    field.setText("" if item is None else str(item))
                self.minors[metric].setValue(axis["minor"])
        finally:
            self._updating = False
        self._validate(preview=preview)

    def _switch_units(self) -> None:
        if self._updating:
            return
        percent = bool(self.ff_units.currentData())
        if percent == self._percent:
            return
        fields = self.axis_fields["ff"]
        converted: dict[str, str] = {}
        try:
            for key in ("min", "max", "tick"):
                text = fields[key].text().strip()
                if not text:
                    continue
                value = Decimal(text).scaleb(2 if percent else -2)
                if not value.is_finite() or abs(value) > AXIS_LIMIT:
                    raise ValueError
                number = value.normalize()
                converted[key] = format(number, "f") if number.adjusted() >= -9 else str(number)
        except ValueError, ArithmeticError:
            with QSignalBlocker(self.ff_units):
                self.ff_units.setCurrentIndex(0 if self._percent else 1)
            self._message(tr("Check FF limits and step before changing units."), error=True)
            return
        self._updating = True
        try:
            for key, text in converted.items():
                fields[key].setText(text)
            self._percent = percent
        finally:
            self._updating = False
        self._changed()

    def style_values(self) -> dict[str, Any]:
        """Return a detached style, raising on invalid ranges instead of silently resetting."""
        style: dict[str, Any] = {"ff_percent": self._percent}
        for key, widget in self.controls.items():
            if isinstance(widget, QCheckBox):
                style[key] = widget.isChecked()
            elif isinstance(widget, QSpinBox):
                style[key] = widget.value()
            elif isinstance(widget, QDoubleSpinBox):
                display, original = self._precision[key]
                style[key] = original if display == widget.value() else widget.value()
            elif isinstance(widget, _ColorField):
                style[key] = widget.value()
            elif isinstance(widget, QComboBox):
                style[key] = widget.currentData()
            elif isinstance(widget, QLineEdit):
                style[key] = widget.text()
        if 0 < style["aspect"] < 0.3:
            raise ValueError(tr("Canvas width / height must be automatic or at least 0.3."))
        axes = {}
        for metric, fields in self.axis_fields.items():
            data: dict[str, Any] = {"minor": self.minors[metric].value()}
            for key, field in fields.items():
                value = field.text().strip()
                if key in ("title", "ylabel"):
                    data[key] = value
                    continue
                try:
                    data[key] = float(value) if value else None
                except ValueError as exc:
                    raise ValueError(
                        tr("{metric} requires numeric limits and step.").format(
                            metric=_METRIC_NAMES[metric]
                        )
                    ) from exc
            try:
                axes[metric] = validated_axis(data)
            except ValueError as exc:
                raise ValueError(f"{_METRIC_NAMES[metric]} — {tr(str(exc))}") from exc
        style["axes"] = axes
        return normalize_style(style)

    def _message(self, message: str, *, error: bool = False) -> None:
        self.status.setText(message)
        self.status.setStyleSheet("color: #bf493a" if error else "")

    def _changed(self) -> None:
        if not self._updating:
            self._validate(preview=True)

    def _validate(self, *, preview: bool) -> bool:
        self._preview.stop()
        try:
            values = self.style_values()
        except ValueError as exc:
            self._message(str(exc), error=True)
            valid = False
        else:
            self.controls["background_color"].setEnabled(not values["transparent"])
            for minor in self.minors.values():
                minor.setEnabled(values["show_minor_ticks"])
            self._message(
                tr("Preview updates as you edit. Save As and Delete change your template library.")
            )
            if preview:
                self._preview.start()
            valid = True
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)
        self.save_button.setEnabled(valid)
        return valid

    def _send_preview(self) -> None:
        self.preview_changed.emit(self.style_values())

    def accept(self) -> None:
        if self._validate(preview=False):
            super().accept()

    def done(self, result: int) -> None:
        self._preview.stop()
        super().done(result)

    def _refresh_templates(self, selected: str = "") -> None:
        with QSignalBlocker(self.templates):
            self.templates.clear()
            self.templates.addItem(tr("Choose a template…"), "")
            for preset in _BUILTINS:
                self.templates.addItem(tr(preset), preset)
            if self._templates:
                self.templates.insertSeparator(self.templates.count())
            for name in sorted(self._templates, key=str.casefold):
                self.templates.addItem(name, name)
            self.templates.setCurrentIndex(max(0, self.templates.findData(selected)))
        self._selection_changed()

    def _selection_changed(self) -> None:
        name = self.templates.currentData()
        self.load_button.setEnabled(bool(name))
        self.delete_button.setEnabled(name in self._templates)

    def _load(self) -> None:
        name = self.templates.currentData()
        values = self._templates.get(name, _BUILTINS.get(name))
        if values is not None:
            self._populate(values)

    def _store(self, templates: dict[str, dict[str, Any]], selected: str = "") -> None:
        self._settings.setValue(_TEMPLATE_KEY, json.dumps(templates, allow_nan=False))
        self._settings.sync()
        if self._settings.status() != QSettings.Status.NoError:
            self._message(
                tr("Unable to save the template library. Check settings permissions."), error=True
            )
            return
        self._templates = templates
        self._refresh_templates(selected)

    def _save(self) -> None:
        if not self._validate(preview=False):
            return
        name, ok = QInputDialog.getText(self, tr("Save style template"), tr("Template name"))
        if not ok:
            return
        name = name.strip()
        if not _valid_name(name):
            self._message(
                tr("Use 1–64 printable characters and a name other than a built-in style."),
                error=True,
            )
            return
        existing = next((n for n in self._templates if n.casefold() == name.casefold()), None)
        if existing is not None:
            if not self._confirm(
                tr("Replace style template"),
                tr("Replace “{name}” with the current settings?").format(name=existing),
            ):
                return
            name = existing
        elif len(self._templates) >= 100:
            self._message(tr("Delete a saved template before adding another."), error=True)
            return
        self._store({**self._templates, name: self.style_values()}, name)

    def _delete(self) -> None:
        name = self.templates.currentData()
        if name in self._templates and self._confirm(
            tr("Delete style template"), tr("Delete “{name}”?").format(name=name)
        ):
            self._store({key: style for key, style in self._templates.items() if key != name})

    def _confirm(self, title: str, question: str) -> bool:
        return (
            QMessageBox.question(
                self,
                title,
                question,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )
