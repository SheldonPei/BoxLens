"""Worker lifecycle and optional Windows notification delivery."""

from datetime import datetime
from queue import Empty, SimpleQueue
import sys
from threading import Event, Thread
from time import monotonic

from PIL import Image, ImageDraw

from ..data import Cancelled


class Jobs:
    def __init__(self, root):
        self.root = root
        self.current = None
        self.entries = []
        self.events = SimpleQueue()

    def start(self, title, work, done, notify, blocking):
        if self.current:
            self.root.notice("另一个任务正在运行。")
            return False
        stop = Event()
        self.current = title, done, notify, blocking, stop
        self.root.job_started(title, blocking)

        def run():
            last = 0.0

            def progress(count, total, message):
                nonlocal last
                now = monotonic()
                if count == total or now - last >= .045:
                    self.events.put(("progress", count, total, message))
                    last = now

            try:
                result = work(progress, stop.is_set)
            except Exception as error:
                self.events.put(("error", error))
            else:
                self.events.put(("done", result))

        Thread(target=run, name="BoxLens job", daemon=True).start()
        self.root.after(40, self._poll)
        return True

    def cancel(self):
        if self.current:
            self.current[-1].set()
            self.root.job_progress(0, 0, "正在取消，等待当前步骤结束…")

    def _poll(self):
        while True:
            try:
                event, *args = self.events.get_nowait()
            except Empty:
                self.root.after(40, self._poll)
                return
            title, done, notify, _, stop = self.current
            if event == "progress":
                if not stop.is_set():
                    self.root.job_progress(*args)
                continue
            value, = args
            self.current = None
            status, detail = self.root.job_finished(title, value, notify)
            self.entries.insert(0, (title, status, detail, datetime.now().strftime("%H:%M:%S")))
            del self.entries[100:]
            self.root.refresh_activity()
            if event == "done":
                done(value)
            elif not isinstance(value, Cancelled):
                self.root.report_error(str(value))
            return


def brand_image():
    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 63, 63), radius=15, fill="#005fb8")
    for x, y, sx, sy in ((15, 15, 1, 1), (49, 15, -1, 1), (15, 49, 1, -1), (49, 49, -1, -1)):
        draw.line((x + 10 * sx, y, x, y, x, y + 10 * sy), fill="#ffffff", width=3)
    draw.ellipse((27, 27, 37, 37), fill="#a4e3ff")
    return image


class DesktopNotifications:
    def __init__(self):
        self.icon = None

    def notify(self, title, message):
        if sys.platform != "win32":
            return
        try:
            import pystray

            if self.icon is None:
                self.icon = pystray.Icon("BoxLens", brand_image(), "框镜 BoxLens")

                def setup(icon):
                    icon.visible = True
                    icon.notify(message[:240], title)

                self.icon.run_detached(setup)
            else:
                self.icon.notify(message[:240], title)
        except (ImportError, OSError, RuntimeError):
            self.icon = None

    def close(self):
        if self.icon:
            self.icon.stop()
