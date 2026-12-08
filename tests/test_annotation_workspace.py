from PIL import Image
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QColor, QKeySequence, QMouseEvent, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget
import pytest

from boxlens.ui.annotation import AnnotationPage
from boxlens.ui.annotation_preferences import AnnotationPreferences
from boxlens.ui.canvas import Canvas
from boxlens.ui.theme import Theme
from boxlens.data import Box


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "annotation.ini"), QSettings.Format.IniFormat)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_canvas_empty_state_tracks_palette_and_crosshair_tracks_pointer(app, settings, tmp_path):
    canvas = Canvas()
    canvas.resize(360, 240)
    palette = canvas.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#332244"))
    canvas.setPalette(palette)
    canvas.set_empty_message("当前筛选下没有图片")
    canvas.show()
    app.processEvents()
    image = canvas.viewport().grab().toImage()
    assert image.pixelColor(3, 3) == QColor("#332244")
    assert len({image.pixelColor(x, y).name() for x in range(100, 260, 2) for y in range(70, 165, 2)}) > 2
    path = tmp_path / "photo.png"
    Image.new("RGB", (300, 200), "white").save(path)
    canvas.set_image(path)
    center = canvas.mapFromScene(150, 100)
    app.sendEvent(canvas.viewport(), QMouseEvent(QEvent.Type.MouseMove, center, canvas.viewport().mapToGlobal(center),
                  Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    marked = canvas.viewport().grab().toImage()
    settings.setValue("annotation/style/crosshair", False)
    canvas.apply_settings(settings)
    blank = canvas.viewport().grab().toImage()
    ratio = marked.devicePixelRatio()
    x, y = round((center.x() - 35) * ratio), round(center.y() * ratio)
    assert any(marked.pixelColor(x, y + dy) != blank.pixelColor(x, y + dy) for dy in (-1, 0, 1))
    canvas.close()


def test_closed_and_floating_panels_follow_page_and_persist_layout(app, settings):
    stack = QStackedWidget()
    page = AnnotationPage(settings)
    stack.addWidget(page)
    stack.addWidget(QWidget())
    stack.resize(1020, 680)
    stack.show()
    app.processEvents()
    page.sample_dock.close()
    page.property_dock.setFloating(True)
    app.processEvents()
    stack.setCurrentIndex(1)
    assert not page.property_dock.isVisible()
    stack.setCurrentIndex(0)
    app.processEvents()
    assert page.property_dock.isFloating() and page.property_dock.isVisible()
    assert page.sample_dock.isHidden()
    stack.close()
    restored = AnnotationPage(settings)
    restored.resize(1020, 680)
    restored.show()
    app.processEvents()
    assert restored.sample_dock.isHidden()
    assert restored.property_dock.isFloating() and restored.property_dock.isVisible()
    restored.sample_dock.toggleViewAction().trigger()
    assert restored.sample_dock.isVisible()
    restored.reset_layout()
    assert all(d.isVisible() and not d.isFloating() for d in (restored.sample_dock, restored.property_dock))
    restored.close()


def test_nested_empty_canvas_uses_live_window_theme(app, settings):
    page = AnnotationPage(settings)
    theme = Theme(page, native_effects=False)
    for name in ("dark", "light", "dark"):
        theme.update(name, force=True)
        page.show()
        app.processEvents()
        assert page.canvas.viewport().grab().toImage().pixelColor(4, 4) == page.palette().color(QPalette.ColorRole.Window)
    page.close()


def test_rendered_box_style_survives_settings_reload(app, settings, tmp_path):
    path = tmp_path / "photo.png"
    Image.new("RGB", (300, 200), "white").save(path)
    for key, value in (("text_color", "#00ff00"), ("background", "#ff0000"), ("opacity", 100),
                       ("line_width", 6.0), ("label_size", 24), ("crosshair", False)):
        settings.setValue(f"annotation/style/{key}", value)
    settings.sync()
    canvas = Canvas()
    canvas.resize(384, 256)
    canvas.apply_settings(QSettings(settings.fileName(), QSettings.Format.IniFormat))
    canvas.show()
    canvas.set_image(path, ("PART",))
    canvas.set_boxes((Box(0, .5, .5, .5, .5),))
    app.processEvents()
    def colors():
        image = canvas.viewport().grab().toImage()
        return {image.pixelColor(x, y).name() for x in range(2, image.width(), 3) for y in range(2, image.height(), 2)}
    assert {"#00ff00", "#ff0000", "#60cdff"} <= colors()
    settings.setValue("annotation/style/opacity", 0)
    canvas.apply_settings(settings)
    assert "#ff0000" not in colors()
    canvas.close()


def test_preferences_rebind_shortcuts_and_reject_conflicts(app, settings):
    page = AnnotationPage(settings)
    preferences = AnnotationPreferences(settings, page.apply_preferences)
    editor = preferences.shortcut_edits["boxes"]
    editor.setKeySequence(QKeySequence("F8"))
    editor.editingFinished.emit()
    settings.sync()
    assert settings.value("annotation/shortcuts/boxes") == "F8"
    preferences.shortcut_edits["fit"].setKeySequence(QKeySequence("F8"))
    preferences.shortcut_edits["fit"].editingFinished.emit()
    assert preferences.shortcut_edits["fit"].keySequence().toString() != "F8"
    page.resize(1020, 680)
    page.show()
    page.activateWindow()
    page.canvas.setFocus()
    app.processEvents()
    QTest.keyClick(page.canvas, Qt.Key.Key_F8)
    assert not page.box_visibility.isChecked()
    page.sample_dock.setFloating(True)
    page.sample_dock.activateWindow()
    page.search.setFocus()
    app.processEvents()
    QTest.keyClick(page.search, Qt.Key.Key_F8)
    assert page.box_visibility.isChecked()
    QTest.keyClicks(page.search, "b")
    assert page.search.text() == "b"
    page.close()
