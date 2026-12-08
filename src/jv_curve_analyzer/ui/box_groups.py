"""Group editing and path-based multi-selection for the box plot workspace."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.box import BoxProject
from jv_curve_analyzer.core.models import AnalysisStatus
from jv_curve_analyzer.core.natural_sort import natural_sort_key
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.translations.measurements import localized_message

ROLE = Qt.ItemDataRole.UserRole
COLORS = ("#337BAB", "#DA8051", "#249A86", "#8562AB", "#BF5868", "#8C9650", "#5985C6")


def swatch(color: str) -> QIcon:
    tile = QPixmap(14, 14)
    tile.fill(QColor(color))
    return QIcon(tile)


class GroupEditor(QDialog):
    def __init__(self, name: str, color: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Group properties"))
        form = QFormLayout(self)
        self.name_field = QLineEdit(name)
        self.name_field.setMinimumWidth(230)
        self.name_field.selectAll()
        form.addRow(tr("Group name"), self.name_field)
        self.color_button = QPushButton()
        self.set_color(color)
        self.color_button.clicked.connect(self.pick)
        form.addRow(tr("Plot color"), self.color_button)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def set_color(self, color: str) -> None:
        self.color_button.setIcon(swatch(color))
        self.color_button.setText(color)

    def pick(self) -> None:
        color = QColorDialog.getColor(QColor(self.color_button.text()), self, tr("Group color"))
        if color.isValid():
            self.set_color(color.name())


class GroupPanel(QWidget):
    changed = Signal()
    inspect_path = Signal(object)

    def __init__(self, project: BoxProject, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setMinimumWidth(310)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        layout.addWidget(split)
        groups = QWidget()
        top = QVBoxLayout(groups)
        top.setContentsMargins(0, 0, 0, 6)
        heading = QHBoxLayout()
        self.group_title = QLabel()
        heading.addWidget(self.group_title)
        heading.addStretch()
        self.new_button = QPushButton(tr("+ New group"))
        self.new_button.setToolTip(tr("Create a group from the selected curves, or an empty group"))
        self.new_button.clicked.connect(self.new_group)
        heading.addWidget(self.new_button)
        top.addLayout(heading)
        self.groups = QListWidget()
        self.groups.setMinimumHeight(70)
        self.groups.setAlternatingRowColors(True)
        self.groups.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.groups.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.groups.setToolTip(
            tr("Drag to reorder groups. Double-click a group to edit its name and color.")
        )
        self.groups.model().rowsMoved.connect(self._reordered)
        self.groups.itemDoubleClicked.connect(self.edit_group)
        self.groups.currentRowChanged.connect(self._selection)
        top.addWidget(self.groups)
        controls = QHBoxLayout()
        self.edit_button = QPushButton(tr("Edit"))
        self.edit_button.clicked.connect(self.edit_group)
        self.delete_button = QPushButton(tr("Dissolve"))
        self.delete_button.setToolTip(tr("Return members to the unassigned list"))
        self.delete_button.clicked.connect(self.dissolve)
        self.up = QPushButton("↑")
        self.down = QPushButton("↓")
        self.up.setAccessibleName(tr("Move group up"))
        self.down.setAccessibleName(tr("Move group down"))
        for arrow in (self.up, self.down):
            arrow.setToolTip(arrow.accessibleName())
            arrow.setFixedWidth(max(26, arrow.fontMetrics().horizontalAdvance(arrow.text()) + 16))
            heading.addWidget(arrow)
        self.up.clicked.connect(lambda: self.shift(-1))
        self.down.clicked.connect(lambda: self.shift(1))
        self.members = QPushButton(tr("Select members"))
        self.members.clicked.connect(self.select_members)
        for button in (self.edit_button, self.delete_button, self.members):
            controls.addWidget(button)
        top.addLayout(controls)
        split.addWidget(groups)
        samples = QWidget()
        bottom = QVBoxLayout(samples)
        bottom.setContentsMargins(0, 6, 0, 0)
        self.count = QLabel()
        bottom.addWidget(self.count)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Filter by file, folder, group or status"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        bottom.addWidget(self.search)
        self.files = QTreeWidget()
        self.files.setHeaderLabels(
            [tr("Source file"), tr("Group"), tr("Status"), tr("Area (cm²)"), tr("Folder")]
        )
        self.files.setRootIsDecorated(False)
        self.files.setAlternatingRowColors(True)
        self.files.setUniformRowHeights(True)
        self.files.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._row_menu)
        self.files.itemDoubleClicked.connect(self._open_row)
        self.files.itemSelectionChanged.connect(self._selection)
        self.files.setToolTip(
            tr("Ctrl/Shift to select. Double-click for details. Right-click to move or exclude.")
        )
        self.files.header().setStretchLastSection(False)
        self.files.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, width in enumerate((145, 95, 106, 90, 250)):
            self.files.setColumnWidth(index, width)
        bottom.addWidget(self.files)
        self.assign_button = QPushButton(tr("Assign selection"))
        self.assign_button.setObjectName("box_assign")
        self.assign_button.clicked.connect(self.assign_selected)
        bottom.addWidget(self.assign_button)
        controls = QHBoxLayout()
        self.unassign = QPushButton(tr("Unassign"))
        self.unassign.clicked.connect(lambda: self.assign(None))
        self.exclude = QPushButton(tr("Exclude"))
        self.exclude.clicked.connect(lambda: self.include(False))
        self.restore = QPushButton(tr("Review / restore"))
        self.restore.clicked.connect(lambda: self.include(True))
        for button in (self.unassign, self.exclude, self.restore):
            controls.addWidget(button)
        bottom.addLayout(controls)
        split.addWidget(samples)
        split.setSizes([220, 430])
        self._rows: dict[Path, QTreeWidgetItem] = {}
        self.refresh()

    def current_name(self) -> str | None:
        item = self.groups.currentItem()
        return str(item.data(ROLE)) if item else None

    def selected(self) -> list[Path]:
        return [
            Path(item.data(0, ROLE)) for item in self.files.selectedItems() if not item.isHidden()
        ]

    def select_paths(self, paths: Sequence[Path]) -> None:
        wanted = set(paths)
        self.files.blockSignals(True)
        self.files.clearSelection()
        first = None
        for path, row in self._rows.items():
            if path in wanted and not row.isHidden():
                row.setSelected(True)
                if first is None:
                    first = row
        self.files.blockSignals(False)
        if first is not None:
            self.files.scrollToItem(first)
        self._selection()

    def select_members(self) -> None:
        self.search.clear()
        self.select_paths(
            [p for p, s in self.project.items.items() if s.group == self.current_name()]
        )

    def _selection(self) -> None:
        group = self.current_name()
        row = self.groups.currentRow()
        for button in (self.edit_button, self.delete_button, self.members):
            button.setEnabled(group is not None)
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < self.groups.count() - 1)
        selected = self.selected()
        self.assign_button.setEnabled(bool(selected and group))
        self.assign_button.setText(
            tr("Assign {count} selected to group").format(count=len(selected))
            if group
            else tr("Select or create a group")
        )
        self.assign_button.setToolTip(
            tr("Move selection to {group}").format(group=group) if group else ""
        )
        self.unassign.setEnabled(any(self.project.items[p].group for p in selected))
        self.exclude.setEnabled(any(self.project.items[p].included for p in selected))
        self.restore.setEnabled(any(not self.project.items[p].included for p in selected))

    def refresh(self, focus: str | None = None) -> None:
        focus = focus or self.current_name()
        selected = self.selected()
        items = self.project.items
        counts = Counter(s.group for s in items.values())
        included = Counter(s.group for s in items.values() if s.included)
        self.group_title.setText(f"<b>{tr('Groups')}</b>  ·  {len(self.project.groups)}")
        self.groups.blockSignals(True)
        self.groups.clear()
        active = 0
        for index, g in enumerate(self.project.groups):
            text = f"{g.name}    ·    n = {included[g.name]}"
            if counts[g.name] > included[g.name]:
                text += (
                    "   ("
                    + tr("{count} excluded").format(count=counts[g.name] - included[g.name])
                    + ")"
                )
            entry = QListWidgetItem(swatch(g.color), text)
            entry.setData(ROLE, g.name)
            self.groups.addItem(entry)
            if g.name == focus:
                active = index
        self.groups.setCurrentRow(active)
        self.groups.blockSignals(False)
        self.count.setText(
            tr("<b>Curves</b>  ·  {count} files  ·  {unassigned} unassigned").format(
                count=len(items), unassigned=counts[None]
            )
        )
        self.files.blockSignals(True)
        self.files.setUpdatesEnabled(False)
        self.files.clear()
        self._rows.clear()
        icons = {g.name: swatch(g.color) for g in self.project.groups}
        names = Counter(p.name.casefold() for p in items)
        for path in sorted(items, key=natural_sort_key):
            s = items[path]
            r = s.record
            label = (
                path.name
                if names[path.name.casefold()] == 1
                else f"{path.parent.name} / {path.name}"
            )
            state = tr(r.status.value.title())
            if not s.included:
                state = tr("Excluded") + " · " + state
            elif s.reviewed:
                state = tr("Reviewed") + " · " + state
            row = QTreeWidgetItem(
                [label, s.group or "—", state, f"{r.pixel_area_cm2:g}", str(path.parent)]
            )
            row.setData(0, ROLE, str(path))
            row.setToolTip(0, str(path))
            row.setToolTip(
                2,
                "\n".join(
                    filter(
                        None,
                        (
                            tr(s.notice),
                            *map(localized_message, r.errors),
                            *map(localized_message, r.warnings),
                        ),
                    )
                )
                or state,
            )
            if s.group:
                row.setIcon(1, icons[s.group])
            if not s.included:
                row.setForeground(2, QColor("#b45936"))
            self.files.addTopLevelItem(row)
            self._rows[path] = row
        self.files.setUpdatesEnabled(True)
        self.files.blockSignals(False)
        self.filter_rows()
        self.select_paths(selected)

    def filter_rows(self) -> None:
        query = self.search.text().strip().casefold()
        self.files.blockSignals(True)
        for path, row in self._rows.items():
            hidden = query not in f"{path} {row.text(1)} {row.text(2)}".casefold()
            if hidden:
                row.setSelected(False)
            row.setHidden(hidden)
        self.files.blockSignals(False)
        self._selection()

    def _open_row(self, row: QTreeWidgetItem, column: int) -> None:
        self.inspect_path.emit(Path(row.data(0, ROLE)))

    def _row_menu(self, position: QPoint) -> None:
        row = self.files.itemAt(position)
        if row is None:
            return
        if not row.isSelected():
            self.select_paths([Path(row.data(0, ROLE))])
        self.context_menu(self.files.viewport().mapToGlobal(position))

    def context_menu(self, position: QPoint) -> None:
        paths = self.selected()
        if not paths:
            return
        menu = QMenu(self)
        if len(paths) == 1:
            menu.addAction(
                tr("View J-V curve and details"), lambda: self.inspect_path.emit(paths[0])
            )
        menu.addAction(tr("New group from selection…"), self.new_group)
        move = menu.addMenu(tr("Move to group"))
        for g in self.project.groups:
            action = move.addAction(swatch(g.color), g.name.replace("&", "&&"))
            action.triggered.connect(lambda checked=False, name=g.name: self.assign(name))
        menu.addAction(tr("Unassign"), lambda: self.assign(None))
        menu.addSeparator()
        menu.addAction(tr("Exclude from statistics"), lambda: self.include(False))
        menu.addAction(tr("Review / restore to statistics"), lambda: self.include(True))
        menu.addSeparator()
        menu.addAction(tr("Remove from project"), self.remove_selected)
        menu.exec(position)
        menu.deleteLater()

    def _changed(self, group: str | None = None) -> None:
        self.refresh(group)
        self.changed.emit()

    def new_group(self) -> None:
        index = len(self.project.groups) + 1
        existing = {g.name.casefold() for g in self.project.groups}
        while tr("Group {index}").format(index=index).casefold() in existing:
            index += 1
        editor = GroupEditor(
            tr("Group {index}").format(index=index), COLORS[(index - 1) % len(COLORS)], self
        )
        while editor.exec():
            name = editor.name_field.text().strip()
            try:
                self.project.create_group(name, editor.color_button.text())
                self.project.assign(self.selected(), name)
            except ValueError as exc:
                QMessageBox.warning(self, tr("Group properties"), tr(str(exc)))
                continue
            self._changed(name)
            self.files.clearSelection()
            break
        editor.deleteLater()

    def edit_group(self) -> None:
        old = self.current_name()
        if old is None:
            return
        editor = GroupEditor(old, self.project.groups[self.groups.currentRow()].color, self)
        while editor.exec():
            name = editor.name_field.text().strip()
            try:
                self.project.edit_group(old, name, editor.color_button.text())
            except ValueError as exc:
                QMessageBox.warning(self, tr("Group properties"), tr(str(exc)))
                continue
            self._changed(name)
            break
        editor.deleteLater()

    def dissolve(self) -> None:
        name = self.current_name()
        if (
            name is not None
            and QMessageBox.question(
                self,
                tr("Dissolve group"),
                tr("Return this group's members to Unassigned? Source files are unchanged."),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.project.remove_group(name)
            self._changed()

    def shift(self, delta: int) -> None:
        name = self.current_name()
        if name is not None:
            self.project.move_group(name, self.groups.currentRow() + delta)
            self._changed(name)

    def _reordered(self) -> None:
        for index in range(self.groups.count()):
            self.project.move_group(str(self.groups.item(index).data(ROLE)), index)
        self.changed.emit()

    def assign_selected(self) -> None:
        if name := self.current_name():
            self.assign(name)

    def assign(self, name: str | None) -> None:
        self.project.assign(self.selected(), name)
        self._changed(name)
        self.files.clearSelection()

    def include(self, enabled: bool) -> None:
        paths = self.selected()
        if enabled:
            flagged = [
                p
                for p in paths
                if self.project.items[p].notice
                or self.project.items[p].record.status is AnalysisStatus.INVALID
            ]
            if flagged:
                text = "\n".join(
                    f"{p.name} — "
                    + (tr(s.notice) or ", ".join(map(localized_message, s.record.errors)))
                    for p in flagged[:5]
                    for s in (self.project.items[p],)
                )
                prompt = QMessageBox(self)
                prompt.setWindowTitle(tr("Review flagged curves"))
                prompt.setTextFormat(Qt.TextFormat.PlainText)
                prompt.setText(
                    tr(
                        "Include available finite metrics from {count} flagged curve(s)? "
                        "This override will be recorded. Missing values cannot be restored."
                    ).format(count=len(flagged))
                    + "\n\n"
                    + text
                )
                prompt.setStandardButtons(
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
                )
                prompt.setDefaultButton(QMessageBox.StandardButton.Cancel)
                if prompt.exec() != QMessageBox.StandardButton.Yes:
                    return
        try:
            self.project.set_included(paths, enabled)
        except ValueError as exc:
            QMessageBox.warning(self, tr("Review curves"), tr(str(exc)))
        self._changed()

    def remove_selected(self) -> None:
        self.project.remove(self.selected())
        self._changed()
