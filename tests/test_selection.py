import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from boxlens.data import scan_dataset


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dataset(tmp_path):
    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    (tmp_path / "classes.txt").write_text("part\n", encoding="utf-8")
    for name in ("a-1", "a-2", "b-3"):
        Image.new("RGB", (24, 24)).save(tmp_path / "images" / f"{name}.png")
        (tmp_path / "labels" / f"{name}.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    return scan_dataset(tmp_path)


def test_file_selection_keeps_checked_files_across_search(app, dataset):
    from boxlens.ui.selection import FileSelectionDialog

    dialog = FileSelectionDialog(None, dataset.samples, ("b-3.png",))
    dialog.search.setText("a-")
    dialog.select_visible.click()
    assert dialog.selected_keys() == ("a-1.png", "a-2.png", "b-3.png")
    dialog.model.setData(dialog.model.index(1, 0), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
    dialog.search.clear()
    assert dialog.selected_keys() == ("a-1.png", "b-3.png")
    dialog.clear_all.click()
    dialog.select_all.click()
    assert dialog.selected_keys() == ("a-1.png", "a-2.png", "b-3.png")


def test_batch_preview_operates_on_explicit_multiple_files(app, dataset):
    from types import SimpleNamespace
    from boxlens.ui.pages import BatchPage

    host = SimpleNamespace(
        show_history=lambda: None,
        annotation=SimpleNamespace(visible_keys={}),
        start_job=lambda title, work, callback: callback(work(None, None)),
    )
    page = BatchPage(host)
    page.set_dataset(dataset)
    page.set_selected_files(("a-1.png", "b-3.png"))
    page.preview()
    assert [entry.sample.key for entry in page.plan.changes] == ["a-1.png", "b-3.png"]
    assert all(sample.label_path.read_text() for sample in dataset.samples)
