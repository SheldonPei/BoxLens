# 框镜 BoxLens

框镜是 Windows 11 上的本地 YOLO 目标检测数据集工具。可以从空白图开始标注、复核已有检测框、查找数据问题，用自己训练的模型生成候选框，再划分并导出数据集。

## 在 Windows 上运行

需要 64 位 Python 3.11 或更新版本。在项目目录打开 PowerShell。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m boxlens
```

环境配置完成后可双击 `run-boxlens.cmd`。也可以把数据集目录或 `data.yaml` 路径作为 `python -m boxlens` 的参数。

### 启用本地 AI 标注

在同一个虚拟环境中安装 CPU 推理依赖。

```powershell
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -e ".[ai]"
```

支持 Ultralytics YOLO Detection 的 `.pt` 和其导出的 `.onnx` 检测模型。AI 页可调整置信度、NMS IoU 和推理尺寸，预览每张图片的候选框，在类别映射中处理名称不同的类别。带固定输入尺寸的 ONNX 模型使用导出时的输入尺寸。PyTorch 检查点应来自自己的训练或可信来源。

## 使用流程

1. **打开数据集**。选择 `data.yaml`，或打开含 `images/` 和 `classes.txt` 的目录。没有标签的图片可直接绘制，首次保存会创建对应的标签文件。也可在「自定义数据路径」指定图片目录、标签目录和 TXT 或 YAML 类别表。
2. **手工标注**。选择图片和新框类别，点击「绘制矩形框」后在画布拖动。关闭绘制模式可选框、拖动和调整四角。右侧可改类或删除。滚轮缩放，按住中键或空格拖动画布。用 `Ctrl+S` 保存，`Ctrl+Z` 撤销，`PgUp` / `PgDn` 逐张浏览。
3. **数据质检**。区分缺失标签、空文件、异常行和已确认负样本。双击问题跳转到对应图片。可按需查找内容完全相同的重复图片并导出 CSV。
4. **批量删改**。按整个数据集或标注页筛选范围执行。预览核对方案后，可导出副本或显式就地写回。类别名称和编号表变更导出到副本。就地写入的标签可从「操作历史」恢复。
5. **AI 标注**。导入模型，选择范围并运行预测，逐张查看虚线候选框和置信度，取消勾选不需要的框。核对类别映射后生成写入预览。默认只为无标注图生成写入计划，勾选追加可以保留人工框并增加候选框。已确认负样本会保留。
6. **划分与导出**。设置比例和随机种子，或者导入分组 CSV。输出包含 `images/`、`labels/`、`data.yaml` 与 `split_manifest.csv`。

分组 CSV 示例。路径可在标注页查看，组内图片总是分到同一个集合。

```csv
path,group
train/camera-a/0001.jpg,video-a
train/camera-a/0002.jpg,video-a
train/camera-b/0001.jpg,video-b
```

## 开发和构建

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\build-boxlens.ps1
```

标准目录包入口为 `dist/BoxLens/BoxLens.exe`。安装 AI 依赖后，运行 `.\build-boxlens.ps1 -IncludeAI` 可生成含 CPU 推理运行时的 `dist/ai/BoxLens/BoxLens.exe`。移动时请保留对应的整个 `BoxLens` 目录。

[制作文档](docs/superpowers/specs/2026-12-08-visual-detection-toolkit-design.md) · [Apache 2.0 许可证](LICENSE)
