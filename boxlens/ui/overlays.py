"""Searchable commands and transient feedback within the main window."""

from PyQt6.QtCore import QEvent, QPoint, QTimer, Qt
from PyQt6.QtWidgets import QFrame, QGraphicsOpacityEffect, QLineEdit, QListWidget, QListWidgetItem

from .common import button, column, row, text_label
from .motion import animation


def fade_in(widget, enabled):
    if not enabled:
        return
    effect = QGraphicsOpacityEffect()
    effect.setOpacity(.18)
    widget.setGraphicsEffect(effect)
    fade = animation(effect, lambda amount: effect.setOpacity(.18 + .82 * amount), 170)
    fade.start()


class CommandPalette(QFrame):
    def __init__(self, host, commands):
        super().__init__(host.centralWidget())
        self.host = host
        self.commands = commands
        self.setObjectName("commandPalette")
        self.setAccessibleName("命令面板")
        self.setFixedWidth(470)
        layout = column(self, margins=(14, 12, 14, 12), spacing=8)
        heading = row()
        heading.addWidget(text_label("快速跳转", "section"), 1)
        heading.addWidget(button("Esc", lambda: self.dismiss(), "flat"))
        layout.addLayout(heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索页面或命令…")
        self.search.setAccessibleName("搜索命令")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.results = QListWidget()
        self.results.setAccessibleName("匹配的命令")
        self.results.setFixedHeight(258)
        self.results.itemActivated.connect(self.execute)
        self.results.itemClicked.connect(self.execute)
        layout.addWidget(self.results)
        self.empty = text_label("没有匹配的命令。", "muted")
        self.empty.setMinimumHeight(55)
        layout.addWidget(self.empty)
        self.hide()

    def refresh(self):
        tokens = self.search.text().casefold().split()
        self.results.clear()
        for group, label, keywords, action, enabled in self.commands:
            haystack = f"{group} {label} {keywords}".casefold()
            if enabled() and all(token in haystack for token in tokens):
                item = QListWidgetItem(f"{label}    ·    {group}", self.results)
                item.setData(Qt.ItemDataRole.UserRole, action)
        found = bool(self.results.count())
        self.results.setVisible(found)
        self.empty.setVisible(not found)
        if found:
            self.results.setCurrentRow(0)
        self.adjustSize()

    def present(self):
        self.search.clear()
        self.refresh()
        self.reposition()
        self.show()
        self.raise_()
        fade_in(self, self.host.motion_enabled())
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def dismiss(self, restore_focus=True):
        if self.isVisible():
            self.hide()
            if restore_focus:
                self.host.command_button.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def execute(self, item):
        if item is not None and self.isVisible():
            action = item.data(Qt.ItemDataRole.UserRole)
            self.dismiss()
            action()

    def reposition(self):
        self.move((self.parentWidget().width() - self.width()) // 2, 72)

    def eventFilter(self, obj, event):
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.results.count():
                delta = 1 if key == Qt.Key.Key_Down else -1
                self.results.setCurrentRow((self.results.currentRow() + delta) % self.results.count())
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.execute(self.results.currentItem())
                return True
        return super().eventFilter(obj, event)


class ToastStack(QFrame):
    def __init__(self, host):
        super().__init__(host.centralWidget())
        self.host = host
        self.setObjectName("toastStack")
        self.setFixedWidth(300)
        self.items = []
        self.body = column(self, spacing=7)
        self.hide()

    def push(self, title, detail, status, action=None):
        toast = QFrame()
        toast.setProperty("role", "toast")
        toast.setProperty("status", status)
        toast.setAccessibleName(title)
        pane = column(toast, margins=(11, 7, 9, 9), spacing=2)
        head = row()
        head.addWidget(text_label(title, "toastTitle", wrap=True), 1)
        dismiss = button("×", lambda: self._remove(toast), "flat")
        dismiss.setFixedWidth(28)
        dismiss.setAccessibleName("关闭通知")
        head.addWidget(dismiss)
        pane.addLayout(head)
        caption = text_label(detail if len(detail) <= 100 else detail[:99] + "…", "caption", wrap=True)
        caption.setToolTip(detail)
        pane.addWidget(caption)
        if action is not None:
            caption, callback = action

            def invoke():
                if callback():
                    self._remove(toast)

            action_row = row()
            action_row.addStretch()
            action_row.addWidget(button(caption, invoke, "flat"))
            pane.addLayout(action_row)
        self.body.insertWidget(0, toast)
        self.items.insert(0, toast)
        if len(self.items) > 3:
            self._remove(self.items[-1])
        expiry = QTimer(toast)
        expiry.setSingleShot(True)
        expiry.timeout.connect(lambda: self._remove(toast))
        expiry.start(10000 if action is not None else 6500)
        self.show()
        self.reposition()
        self.raise_()
        fade_in(toast, self.host.motion_enabled())

    def _remove(self, widget):
        if widget in self.items:
            self.items.remove(widget)
            self.body.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
            self.setVisible(bool(self.items))
            self.reposition()

    def reposition(self):
        self.adjustSize()
        self.move(QPoint(self.parentWidget().width() - self.width() - 16, 62))


class WorkspaceGuide(QFrame):
    def __init__(self, host):
        super().__init__(host.centralWidget())
        self.host = host
        self.setObjectName("workspaceGuide")
        self.setFixedWidth(290)
        self.steps = (
            (host.opener, "打开数据集", "选择数据集文件夹。已有 data.yaml 时，可以直接用旁边的 YAML 入口。"),
            (host.command_button, "快速跳转", "按 Ctrl+K 搜索页面和操作。用方向键选择，按 Enter 执行。"),
            (host.activity_button, "跟踪任务", "在任务中心查看进度、结果和取消操作。可以切回其他页面继续查看项目。"),
        )
        self.index = 0
        self.highlight = QFrame(host.centralWidget())
        self.highlight.setObjectName("guideHighlight")
        self.highlight.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.highlight.hide()
        layout = column(self, margins=(12, 10, 12, 12), spacing=8)
        heading = row()
        self.title = text_label("", "section")
        self.counter = text_label("", "badge")
        heading.addWidget(self.title, 1)
        heading.addWidget(self.counter)
        layout.addLayout(heading)
        self.message = text_label("", "", wrap=True)
        layout.addWidget(self.message)
        actions = row()
        actions.addWidget(button("关闭", self.dismiss, "flat"))
        actions.addStretch()
        self.previous = button("上一步", self._previous)
        self.next = button("下一步", self._next, "primary")
        actions.addWidget(self.previous)
        actions.addWidget(self.next)
        layout.addLayout(actions)
        self.hide()

    def start(self):
        self.index = 0
        self._show_step()
        self.next.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _show_step(self):
        _, title, message = self.steps[self.index]
        self.title.setText(title)
        self.message.setText(message)
        self.counter.setText(f"{self.index + 1} / {len(self.steps)}")
        self.previous.setEnabled(self.index > 0)
        self.next.setText("完成" if self.index == len(self.steps) - 1 else "下一步")
        self.adjustSize()
        self.show()
        self.reposition()
        self.highlight.show()
        self.highlight.raise_()
        self.raise_()
        fade_in(self, self.host.motion_enabled())

    def _next(self):
        if self.index == len(self.steps) - 1:
            self.dismiss()
        else:
            self.index += 1
            self._show_step()

    def _previous(self):
        if self.index > 0:
            self.index -= 1
            self._show_step()

    def dismiss(self):
        self.hide()
        self.highlight.hide()

    def reposition(self):
        if not self.isVisible():
            return
        target = self.steps[self.index][0]
        surface = self.parentWidget()
        corner = target.mapTo(surface, QPoint())
        self.highlight.setGeometry(corner.x() - 3, corner.y() - 3, target.width() + 6, target.height() + 6)
        x = max(10, min(corner.x(), surface.width() - self.width() - 12))
        self.move(x, corner.y() + target.height() + 12)
