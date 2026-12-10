from concurrent.futures import ThreadPoolExecutor
import tkinter as tk

import customtkinter as ctk
import pytest

from boxlens.training import TrainingCancelled, TrainingResult


@pytest.fixture(scope="module")
def root_window():
    try:
        root = ctk.CTk()
    except tk.TclError as error:
        pytest.skip(f"Tk display unavailable: {error}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def training_page(tmp_path, root_window):
    from boxlens.ctk_ui.training import TrainingPage

    class Host:
        busy = False
        settings = {}

        def __init__(self):
            self.trusted = []
            self.errors = []
            self.notices = []
            self.models = []
            self.evaluations = []
            self.job = None

        def confirm_checkpoint(self, path):
            self.trusted.append(path)
            return True

        def start_job(self, title, work, done, *, notify=False, blocking=True):
            self.job = (work, done, notify, blocking)
            return True

        def notice(self, message):
            self.notices.append(message)

        def report_error(self, message):
            self.errors.append(message)

        def use_model(self, path, purpose, *, data_yaml=None):
            if purpose == "evaluation":
                self.evaluations.append((path, data_yaml))
            else:
                self.models.append((path, purpose))

    host = Host()
    page = TrainingPage(root_window, host)
    data, weights = tmp_path / "data.yaml", tmp_path / "local.pt"
    data.touch()
    weights.touch()
    page.set_data_yaml(data)
    page.set_weights(weights)
    page.output_path.insert(0, str(tmp_path))
    yield page, host, data, weights
    page.destroy()
    root_window.update_idletasks()


def test_training_validates_image_size_before_checkpoint_confirmation(training_page):
    page, host, _, _ = training_page
    size = page.controls["imgsz"]
    size.delete(0, "end")
    size.insert(0, "33")
    page.run_button.invoke()

    assert any("32" in message for message in host.errors)
    assert host.trusted == []
    assert host.job is None


def test_training_worker_updates_log_and_exposes_best_checkpoint(training_page, tmp_path, monkeypatch):
    from boxlens.ctk_ui import training as gui

    page, host, data, weights = training_page
    best = tmp_path / "best.pt"
    best.touch()

    def train(options, *, progress, cancelled):
        assert options.data == data and options.weights == weights
        assert not cancelled()
        progress(1, 100, "mAP50 0.75")
        return TrainingResult(tmp_path, 1, best, best, None)

    monkeypatch.setattr(gui, "train_detector", train)
    page.run_button.invoke()
    work, done, notify, blocking = host.job
    with ThreadPoolExecutor() as pool:
        value = pool.submit(work, lambda *_: None, lambda: False).result()
    done(value)
    monitor = page._monitor
    monitor.use_best.invoke()
    page.set_data_yaml(tmp_path / "next-data.yaml")
    monitor.evaluate_best.invoke()

    assert host.trusted == [weights]
    assert notify and not blocking
    assert monitor.epoch_counter.getvar(str(monitor.epoch_counter.cget("textvariable"))) == "1 / 100"
    assert "mAP50 0.75" in monitor.activity.get("1.0", "end")
    assert monitor.open_output.cget("state") == "normal"
    assert host.models == [(best, "ai")]
    assert host.evaluations == [(best, data)]


def test_cancelling_training_reenables_configuration_and_keeps_outputs(training_page, tmp_path, monkeypatch):
    from boxlens.ctk_ui import training as gui

    page, host, _, _ = training_page

    def train(options, *, progress, cancelled):
        assert cancelled()
        raise TrainingCancelled(tmp_path)

    monkeypatch.setattr(gui, "train_detector", train)
    page.run_button.invoke()
    work, done, _, _ = host.job
    assert page.controls["epochs"].cget("state") == "disabled"
    page.cancel_button.invoke()
    with ThreadPoolExecutor() as pool:
        done(pool.submit(work, lambda *_: None, lambda: False).result())

    assert page.run_button.cget("state") == "normal"
    assert page.controls["epochs"].cget("state") == "normal"
    assert page._monitor.open_output.cget("state") == "normal"
    assert page._monitor.use_best.cget("state") == "disabled"
