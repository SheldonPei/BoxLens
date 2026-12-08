# 框镜 BoxLens 工作流升级

把选图、标注、清理、训练和推理放在同一个 Windows 项目里。标注工作区采用中央画布加独立停靠面板。外观继续使用 Windows 主题与现有 Qt 组件，统一控件边距和状态，减少重边框。 [CVAT 工作区](https://docs.cvat.ai/docs/annotation/annotation-editor/main-screen/) · [Qt 停靠组件](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QDockWidget.html)

- 在批量页提供整库、标注页筛选和独立文件选择三种范围。文件选择支持搜索、Ctrl、Shift、全选可见与全选整库。预览和执行使用同一份范围。
- 提供画布十字线、标注视觉设置和快捷键编辑。保存停靠布局，允许隐藏、拖动、浮动和复位。
- 设置页收纳主题、标注、通知与版本检查。后台任务显示计数、百分比或当前阶段，完成事件可用 Windows 系统托盘通知。
- 使用独立进程训练 YOLO 目标检测。基础模式控制数据、权重、设备和训练量。高级模式提供优化器、学习率、复现和增强参数。 [Ultralytics 训练文档](https://docs.ultralytics.com/modes/train/)
- 通过 GitHub Releases 加载自定义权重仓库和检查应用新版。下载支持取消和完整性校验，下载的本地权重可传给 AI 标注或训练。 [GitHub Releases API](https://docs.github.com/en/rest/releases/releases)
- 验证多选范围、训练产物、停靠快捷键、进度和版本比较的测试，再核对 Windows AI 目录包可以构建。
