"""Command-line entry point for the BoxLens desktop app."""

from __future__ import annotations

import argparse
import multiprocessing
import os
import shutil
import subprocess
import sys
from pathlib import Path

from boxlens import __version__


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--training-worker":
        from boxlens.training import worker_main

        return worker_main(argv[1:])
    parser = argparse.ArgumentParser(prog="BoxLens", description="框镜 · YOLO 数据集工具")
    parser.add_argument("dataset", nargs="?", type=Path)
    parser.add_argument("--qt", action="store_true", help="打开旧版 Qt 工作台")
    parser.add_argument("--version", action="version", version=f"BoxLens {__version__}")
    options = parser.parse_args(argv)
    if not options.qt:
        desktop = Path(__file__).resolve().parent.parent / "desktop"
        electron = desktop / "node_modules" / "electron" / "cli.js"
        if not (desktop / "renderer" / "index.html").is_file() or not electron.is_file():
            parser.error("请先在 desktop 目录运行 npm ci 和 npm run build，或使用 BoxLens.exe。")
        node = shutil.which("node")
        if node is None:
            parser.error("找不到 Node.js。请安装 Node.js 22.12 或更新版本。")
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        command = [node, str(electron), "."]
        if options.dataset is not None:
            command.append(str(options.dataset.resolve()))
        return subprocess.call(
            command, cwd=desktop, env={**os.environ, "BOXLENS_PYTHON": str(python)},
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    return _qt_main(options.dataset)


def _qt_main(dataset):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    from boxlens.ui.window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("BoxLens")
    window = MainWindow()
    window.show()
    if dataset is not None:
        QTimer.singleShot(0, lambda: window.open_path(dataset))
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
