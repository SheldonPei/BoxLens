from types import SimpleNamespace
import tkinter as tk

import customtkinter as ctk
from PIL import Image
import pytest

from boxlens.data import Dataset, Sample, image_signature
from boxlens.inference import ImagePrediction, Prediction, PredictionSet


@pytest.fixture(scope="module")
def root_window():
    try:
        root = ctk.CTk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.geometry("1060x720")
    try:
        yield root
    finally:
        root.destroy()


@pytest.fixture
def window(root_window):
    yield root_window
    for child in root_window.winfo_children():
        child.destroy()
    root_window.update()


@pytest.fixture
def dataset(tmp_path):
    path = tmp_path / "part.png"
    Image.new("RGB", (200, 100), "white").save(path)
    sample = Sample("part.png", path, tmp_path / "part.txt", "train", (), "missing", (200, 100),
                    image_signature(path), None)
    return Dataset(tmp_path, tmp_path, ("part", "bolt"), (sample,), ())


def test_dragging_on_the_canvas_writes_normalized_coordinates(window, dataset):
    from boxlens.ctk_ui.canvas import Canvas

    changes = []
    canvas = Canvas(window, on_changed=changes.append)
    canvas.pack(fill="both", expand=True)
    canvas.set_image(dataset.samples[0].image_path, dataset.classes)
    canvas.set_draw_class(1)
    window.update()
    left, top, width, height = canvas.image_bounds
    for event, x, y in (
        ("<ButtonPress-1>", .25, .25),
        ("<B1-Motion>", .75, .75),
        ("<ButtonRelease-1>", .75, .75),
    ):
        canvas.event_generate(event, x=round(left + width * x), y=round(top + height * y))
    window.update()
    result, = changes
    box, = result
    assert box.class_id == 1
    assert (box.cx, box.cy, box.width, box.height) == pytest.approx((.5, .5, .5, .5), abs=.01)


def test_side_panels_return_to_dock_after_the_page_is_hidden(window, dataset):
    from boxlens.ctk_ui.annotation import AnnotationPage

    settings = {}
    page = AnnotationPage(window, SimpleNamespace(settings=settings))
    page.pack(fill="both", expand=True)
    page.set_dataset(dataset)
    window.update()
    page.workspace.set_panel("properties", "floating")
    window.update()
    panel = page.workspace.panels["properties"].frame
    assert panel.winfo_toplevel() is panel and panel.winfo_ismapped()
    page.pack_forget()
    window.update()
    assert not panel.winfo_ismapped()
    page.pack(fill="both", expand=True)
    window.update()
    assert panel.winfo_ismapped()
    page.reset_layout()
    window.update()
    assert panel.winfo_toplevel() is window and panel.winfo_ismapped()


def test_ai_preview_excludes_a_rejected_detection(window, dataset):
    from boxlens.ctk_ui.ai import AIPage

    previews = []
    host = SimpleNamespace(settings={}, show_ai_preview=previews.append)
    host.start_job = lambda _title, work, done, **kwargs: done(work(None, None))
    page = AIPage(window, host)
    page.pack(fill="both", expand=True)
    page.set_dataset(dataset)
    first = Prediction(0, .9, .25, .25, .2, .2)
    second = Prediction(1, .8, .65, .65, .2, .2)
    page._show_results(PredictionSet(dataset.classes, (ImagePrediction(dataset.samples[0], (first, second)),)))
    page._set_candidate(dataset.samples[0].key, 0, False)
    page.prepare()
    plan, = previews
    change, = plan.changes
    assert change.after == b"1 0.65 0.65 0.2 0.2\n"
