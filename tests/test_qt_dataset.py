import subprocess

from PIL import Image
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QFileDialog
import pytest

from boxlens.environment import EnvironmentCheck
from boxlens.ui.selection import FileSelectionDialog
from boxlens.video import ffmpeg_executable
from conftest import wait_for


@pytest.fixture
def dataset_window(window, tmp_path):
    root = tmp_path / "dataset"
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("工件\n", encoding="utf-8")
    for number in range(3):
        Image.new("RGB", (32, 32), "white").save(root / "images" / f"{number}.png")
        (root / "labels" / f"{number}.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    window.open_path(root)
    wait_for(lambda: not window.busy)
    assert len(window.dataset.samples) == 3
    return window


def test_batch_previews_only_selected_files(dataset_window):
    window = dataset_window
    window.navigation["batch"].click()
    page = window.pages["batch"]

    page.set_selected_files(("0.png", "2.png"))
    page.preview_button.click()
    wait_for(lambda: page.plan is not None)

    assert [change.sample.key for change in page.plan.changes] == ["0.png", "2.png"]
    assert all(sample.label_path.read_text(encoding="utf-8") for sample in window.dataset.samples)

def test_file_picker_checks_persist_across_layout_switches_and_search(dataset_window):
    window = dataset_window
    picker = FileSelectionDialog(window, window.dataset.samples, ("0.png",))
    picker.show()
    try:
        picker.mode.button(1).click()
        assert picker.stack.currentWidget() is picker.gallery
        item = picker.tiles.index(2)
        assert picker.tiles.setData(item, Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
        assert picker.selected_keys() == ("0.png", "2.png")

        picker.search.setText("1.png")
        picker.select_visible.click()
        picker.mode.button(0).click()
        assert picker.model.rowCount() == 1
        assert picker.selected_keys() == ("0.png", "1.png", "2.png")
        picker.search.setText("missing")
        assert picker.clear_search.isVisible()
        picker.clear_search.click()
        assert picker.model.rowCount() == 3
    finally:
        picker.close()


def test_split_near_duplicates_stay_in_the_page_and_link_to_annotation(dataset_window):
    window = dataset_window
    window.navigation["split"].click()
    page = window.pages["split"]
    page.ratios[0].setValue(82)
    assert not page.preview_button.isEnabled()
    assert "102%" in page.ratio_total.text()
    page.ratios[0].setValue(80)
    page.preview_button.click()
    wait_for(lambda: page.plan is not None)
    assert {assignment.split for assignment in page.plan.entries} == {"train", "val", "test"}

    page.duplicates.click()
    wait_for(lambda: page.stack.currentWidget() is page.similarities)
    assert len(page.similarities.pairs) == 3
    assert [widget for widget in QApplication.topLevelWidgets() if widget.isVisible()] == [window]

    page.similarities.view.selectRow(0)
    sample = page.similarities.pairs[0][1].sample
    page.similarities.right.click()
    assert window.active_page == "annotation"
    assert window.annotation.current_sample.key == sample.key


def test_quality_similarity_uses_inline_controls_and_comparison(dataset_window):
    window = dataset_window
    window.navigation["quality"].click()
    page = window.pages["quality"]
    page.similarity_button.click()
    assert page.similarity_options.isVisible()
    page.threshold.setText("999")
    assert not page.detect_similarity.isEnabled()
    page.threshold.setText("6")
    page.detect_similarity.click()
    wait_for(lambda: page.stack.currentWidget() is page.similarities)

    assert len(page.similarities.pairs) == 3
    page.similarities.view.selectRow(0)
    wait_for(lambda: not page.similarities.preview.pending)
    assert page.similarities.preview_panel.isVisible()
    assert all(picture is not None for picture in page.similarities.preview.pictures)
    page.similarities.slider.setValue(80)
    assert page.similarities.preview.position == 80
    assert [widget for widget in QApplication.topLevelWidgets() if widget.isVisible()] == [window]


def test_environment_refresh_updates_inline_details(window, monkeypatch):
    checks = []

    def inspect(*, progress, cancelled):
        assert not cancelled()
        checks.append(True)
        progress(1, 1, "CUDA")
        return (EnvironmentCheck("CUDA", "warning", "当前 PyTorch 为 CPU 版。"),)

    monkeypatch.setattr("boxlens.ui.environment.check_environment", inspect)
    overview = window.pages["overview"]
    panel = overview.environment
    assert panel.model.rows[0] == ("CUDA", "待检测", "")
    assert panel.window() is window

    overview.environment_button.click()
    wait_for(lambda: bool(panel.results))
    assert panel.model.rows[0] == ("CUDA", "注意", "当前 PyTorch 为 CPU 版。")
    panel.view.setCurrentIndex(panel.model.index(0, 0))
    assert panel.detail.toPlainText() == "当前 PyTorch 为 CPU 版。"

    overview.environment_button.click()
    wait_for(lambda: not window.busy)
    assert len(checks) == 2
    assert overview.environment_button.isEnabled()


def test_video_frames_export_from_navigation_without_a_dataset(window, tmp_path, monkeypatch):
    source_directory = tmp_path / "videos"
    source_directory.mkdir()
    source = source_directory / "clip.mkv"
    subprocess.run(
        [ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i", "color=white:s=32x32:r=2:d=2",
         "-c:v", "ffv1", "-threads", "1", str(source)],
        check=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    destination = tmp_path / "frames"
    destination.mkdir()
    paths = iter((str(source_directory), str(destination)))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: next(paths))

    assert window.dataset is None
    window.navigation["video"].click()
    page = window.pages["video"]
    page.add_folder.click()
    wait_for(lambda: bool(page.videos))
    page.choose_output.click()
    page.start.click()
    wait_for(lambda: page.videos[source.resolve()].status == "done")

    assert len(list(destination.rglob("*.jpg"))) == 2
    assert page.videos[source.resolve()].frames == 2
    assert window.dataset is None
