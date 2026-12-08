"""Command-line entry point for the BoxLens desktop app."""

from __future__ import annotations

import argparse
import multiprocessing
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
    parser.add_argument("--version", action="version", version=f"BoxLens {__version__}")
    options = parser.parse_args(argv)
    from boxlens.ctk_ui.window import MainWindow

    window = MainWindow()
    if options.dataset is not None:
        window.after(0, lambda: window.open_path(options.dataset))
    window.mainloop()
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
