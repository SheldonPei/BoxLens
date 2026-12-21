"""Native drop targets for local inputs."""

from pathlib import Path

from PyQt6.QtWidgets import QFrame


class LocalFileDrop(QFrame):
    def __init__(self, accept_paths, on_drop):
        super().__init__()
        self._accept_paths = accept_paths
        self._on_drop = on_drop
        self.setProperty("role", "drop")
        self.setProperty("dragOver", False)
        self.setAcceptDrops(True)

    def _paths(self, event):
        urls = event.mimeData().urls()
        if not urls or any(not url.isLocalFile() for url in urls):
            return ()
        paths = tuple(Path(url.toLocalFile()) for url in urls)
        return paths if self._accept_paths(paths) else ()

    def _show_drag(self, active):
        if active != self.property("dragOver"):
            self.setProperty("dragOver", active)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

    def dragEnterEvent(self, event):
        accepted = bool(self._paths(event))
        self._show_drag(accepted)
        if accepted:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._show_drag(False)
        event.accept()

    def dropEvent(self, event):
        paths = self._paths(event)
        self._show_drag(False)
        if paths:
            event.acceptProposedAction()
            self._on_drop(paths)
        else:
            event.ignore()
