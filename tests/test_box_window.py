"""End-to-end source selection, review, persistence and export for desktop box plots."""

from pathlib import Path
from xml.etree import ElementTree

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from jv_curve_analyzer.services.analysis_service import AnalysisService
from jv_curve_analyzer.services.folder_scanner import is_supported_measurement_csv
from jv_curve_analyzer.ui.box_groups import GroupEditor
from jv_curve_analyzer.ui.box_window import BoxWindow
from jv_curve_analyzer.ui.main_window import MainWindow


def settings(tmp_path):
    return QSettings(str(tmp_path / "isolated.ini"), QSettings.Format.IniFormat)


def curves(folder: Path, count: int):
    source = (Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv").read_bytes()
    folder.mkdir(exist_ok=True)
    paths = [folder / f"Cell {i+1}.csv" for i in range(count)]
    for path in paths:
        path.write_bytes(source)
    return paths


@pytest.fixture
def box(qtbot, tmp_path, monkeypatch):
    window = BoxWindow(settings(tmp_path), 0.049)
    qtbot.addWidget(window, before_close_func=lambda w: setattr(w, "dirty", False))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(str(args)))
    window.show()
    return window


def name_group(name):
    def fill():
        editor = QApplication.activeModalWidget()
        assert isinstance(editor, GroupEditor)
        editor.name_field.setText(name)
        editor.accept()

    QTimer.singleShot(0, fill)


def test_twenty_curves_nonadjacent_assignment_and_review(box, qtbot, tmp_path):
    paths = curves(tmp_path, 20)
    box.read_sources(paths)
    qtbot.waitUntil(lambda: box.task is None, timeout=5000)
    panel = box.panel
    for label, indices in (("Control", [0, 2, 4]), ("Treatment", [1, 3, 5])):
        for index in indices:
            row = panel.files.topLevelItem(index)
            panel.files.scrollToItem(row)
            qtbot.mouseClick(
                panel.files.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ControlModifier,
                # The full row extends past the viewport on compact screens.
                pos=QPoint(25, panel.files.visualItemRect(row).center().y()),
            )
        assert set(panel.selected()) == {paths[i] for i in indices}
        name_group(label)
        panel.new_button.click()
        assert len(box.project.values(label, "voc", True)) == 3
    assert sum(s.group is None for s in box.project.items.values()) == 14
    assert len(box.canvas.panels) == 4
    assert box.project.values("Control", "ff", True)[0][1] == pytest.approx(77.90352008)
    panel.select_paths(paths[:1])
    panel.assign("Treatment")
    assert len(box.project.values("Control", "ff", True)) == 2
    assert len(box.project.values("Treatment", "ff", True)) == 4
    panel.select_paths(paths[:1])
    panel.exclude.click()
    assert len(box.project.values("Treatment", "ff", True)) == 3
    panel.restore.click()
    assert len(box.project.values("Treatment", "ff", True)) == 4
    panel.up.click()
    assert box.project.groups[0].name == "Treatment"
    box.tabs.setCurrentIndex(1)
    assert box.stats.rowCount() == 8
    assert box.stats.item(0, 3).text() == "4"
    box.tabs.setCurrentIndex(0)
    box.canvas.metric_changed.emit("jsc")
    assert box.current_metric == "jsc" and len(box.canvas.panels) == 1
    box.canvas.metric_changed.emit(None)
    assert len(box.canvas.panels) == 4


def test_folder_merge_reload_foreign_edit_and_missing_source(box, qtbot, tmp_path, monkeypatch):
    paths = []
    for folder in ("A", "B"):
        paths.extend(curves(tmp_path / folder, 2))
        box.read_sources([], tmp_path / folder)
        qtbot.waitUntil(lambda: box.task is None, timeout=5000)
    assert len(box.project.items) == 4
    box.panel.select_paths(paths)
    name_group("Group 1")
    box.panel.new_group()
    box.panel.select_paths([paths[-1]])
    box.panel.exclude.click()
    box.background.setChecked(True)
    box.options["axes"]["pce"]["min"] = 15.0
    target = tmp_path / "Groups.jvbox"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    assert box.save_as()
    assert box.save_project()
    box.new_project()
    paths[0].unlink()
    box.load_path(target)
    qtbot.waitUntil(lambda: box.task is None, timeout=5000)
    assert len(box.project.items) == 4
    assert box.project.items[paths[0]].notice
    assert not box.project.items[paths[-1]].included
    assert len(box.project.values("Group 1", "jsc", True)) == 2
    assert box.background.isChecked()
    assert box.options["axes"]["pce"]["min"] == 15.0
    target.write_bytes(target.read_bytes() + b" ")
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    assert not box.save_project()
    assert target.read_bytes().endswith(b" ")


def test_table_and_separate_plot_exports(box, tmp_path, monkeypatch):
    paths = curves(tmp_path, 3)
    box.add_records(AnalysisService().analyze_paths(paths, pixel_area_cm2=0.049))
    box.project.create_group("Control", "#3377aa")
    box.panel.select_paths(paths)
    box.panel.assign("Control")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    box.output("split", "svg")
    for metric in ("voc", "jsc", "ff", "pce"):
        root = ElementTree.parse(tmp_path / f"jv_box_{metric}.svg").getroot()
        assert root.tag.endswith("}svg")
        assert not root.findall(".//{*}image")
    for raw in (True, False):
        output = tmp_path / f"renamed-{raw}.csv"
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *a, target=output, **kw: (str(target), "")
        )
        box.save_table(raw)
        assert not is_supported_measurement_csv(output)
        assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    if QApplication.platformName() == "offscreen":
        for fmt in ("png", "svg"):
            box.output("copy", fmt)
            assert (
                QApplication.clipboard()
                .mimeData()
                .hasFormat("image/png" if fmt == "png" else "image/svg+xml")
            )
        QApplication.clipboard().clear()


def test_main_selection_shortcut_close_guard_and_update_deferral(qtbot, tmp_path, monkeypatch):
    main = MainWindow(settings=settings(tmp_path))
    qtbot.addWidget(main)
    paths = curves(tmp_path, 6)
    records = AnalysisService().analyze_paths(paths, pixel_area_cm2=0.049)
    main.results_panel.set_records(records)
    main._dataset_is_fresh = True
    main.results_panel.restore_selection(paths[::2])
    main.box_action.trigger()
    w = main.box_window
    assert w and main.updates.busy()
    try:
        assert set(w.panel.selected()) == set(paths[::2])
        name_group("Control")
        w.panel.new_group()
        main.results_panel.restore_selection(paths[1::2])
        name_group("Other")
        main._group_selection()
        assert len(w.project.values("Control", "ff", True)) == 3
        assert len(w.project.values("Other", "ff", True)) == 3
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Cancel)
        assert not main.close()
        assert main.box_window is w
    finally:
        w.dirty = False
        w.close()
    assert main.box_window is None and not main.updates.busy()


def test_empty_and_invalid_records_do_not_enter_plot(box, tmp_path, qtbot):
    bad = tmp_path / "bad.csv"
    bad.write_text("wrong,header\n1,2\n")
    box.read_sources([bad])
    qtbot.waitUntil(lambda: box.task is None)
    box.panel.select_paths([bad])
    name_group("Failed")
    box.panel.new_group()
    assert not box.project.items[bad].included
    assert box.stack.currentWidget() is box.empty
    box.panel.search.setText("bad")
    box.panel.select_paths([bad])
    box.panel.remove_selected()
    assert not box.project.items
