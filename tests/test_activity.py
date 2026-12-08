from PySide6.QtWidgets import QApplication


def test_activity_tracks_counts_progress_and_result():
    from boxlens.ui.activity import ActivityDialog

    app = QApplication.instance() or QApplication([])
    dialog = ActivityDialog()
    try:
        dialog.start("划分数据")
        dialog.update_progress(2, 7, "正在复制图像")
        assert "2 / 7" in dialog.progress_text.text()
        assert "28%" in dialog.progress_text.text()
        dialog.finish("success", "已保存")
        assert dialog.model.data(dialog.model.index(0, 0)) == "划分数据"
        assert dialog.model.data(dialog.model.index(0, 1)) == "已完成"
        assert dialog.model.data(dialog.model.index(0, 2)) == "已保存"
    finally:
        dialog.close()
