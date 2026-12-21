"""Private JSON-lines worker for the BoxLens Electron application."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, is_dataclass
import json
import math
import multiprocessing
from pathlib import Path
import sys
from threading import Event, Lock
import traceback


def _json_value(value):
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value):
        return _json_value(asdict(value))
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def serve():
    from boxlens import __version__
    from boxlens.data import Cancelled
    from boxlens.desktop_dataset import COMMANDS as dataset
    from boxlens.desktop_models import COMMANDS as models
    from boxlens.desktop_utilities import COMMANDS as utilities

    # Libraries can write regular console logs. Only framed replies go to the pipe.
    output = sys.stdout
    sys.stdout = sys.stderr
    if sys.platform == "win32":
        # Initialize the optional native runtime on the main thread before AI jobs can import it.
        try:
            import numpy
        except ImportError:
            pass
    commands = {
        **dataset, **models, **utilities,
        "system.ping": lambda args, emit, cancelled: {"version": __version__},
    }
    writes, pending_lock = Lock(), Lock()
    pending = {}

    def send(message):
        line = json.dumps(_json_value(message), ensure_ascii=False, allow_nan=False)
        with writes:
            output.write(line + "\n")
            output.flush()

    def execute(request, stop):
        request_id = request["id"]

        def emit(event):
            if not stop.is_set():
                send({"id": request_id, "event": event})

        try:
            if stop.is_set():
                raise Cancelled("任务已取消。")
            action = request["action"]
            handler = commands.get(action)
            if handler is None:
                raise ValueError(f"未知请求：{action}")
            result = handler(request.get("args", {}), emit, stop.is_set)
            send({"id": request_id, "result": result})
        except Cancelled as error:
            send({"id": request_id, "error": str(error) or "任务已取消。", "cancelled": True})
        except (ValueError, OSError, RuntimeError, ImportError) as error:
            send({"id": request_id, "error": str(error) or type(error).__name__})
        except Exception as error:
            traceback.print_exc()
            send({"id": request_id, "error": str(error) or type(error).__name__})
        finally:
            with pending_lock:
                pending.pop(request_id, None)

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="boxlens") as workers:
        try:
            for line in sys.stdin:
                try:
                    request = json.loads(line)
                    if not isinstance(request, dict) or not isinstance(request.get("id"), str):
                        continue
                except (ValueError, TypeError):
                    continue
                request_id = request["id"]
                with pending_lock:
                    if request.get("cancel") is True:
                        if stop := pending.get(request_id):
                            stop.set()
                    elif request_id not in pending:
                        stop = pending[request_id] = Event()
                        workers.submit(execute, request, stop)
        finally:
            with pending_lock:
                for stop in pending.values():
                    stop.set()
    return 0


def main():
    if sys.argv[1:2] == ["--training-worker"]:
        from boxlens.training import worker_main

        return worker_main(sys.argv[2:])
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    return serve()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
