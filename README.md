<h1 align="center">
  <img src="docs/assets/boxlens-cover.webp" alt="框镜 BoxLens" width="1600">
</h1>

<p align="center">
  <strong>Windows 11 上的本地 YOLO 目标检测工作台</strong><br>
  标注 → 质检 → 划分 → 训练 → 测试集评估
</p>

<p align="center">
  <strong><a href="#在-windows-上运行">快速开始 →</a></strong>
  &nbsp;·&nbsp;
  <a href="#界面预览">界面预览</a>
  &nbsp;·&nbsp;
  <a href="#功能一览">功能一览</a>
  &nbsp;·&nbsp;
  <a href="https://github.com/SheldonPei/BoxLens/issues">问题反馈</a>
</p>

## 界面预览

![BoxLens 手工标注界面。中央画布显示带检测框的齿轮，左右面板分别显示图片和标注详情。](docs/assets/boxlens-annotation.webp)

<details>
<summary>查看测试集评估界面</summary>

![BoxLens 测试集评估界面。四宫格分别显示真实标注、正确检出、误检和漏检。](docs/assets/boxlens-evaluation.webp)

截图使用齿轮示例和演示预测。

</details>

<sub>封面与截图所用齿轮素材来自 TheDigitalArtist（CC0）。<a href="https://commons.wikimedia.org/wiki/File:Gears-686316.jpg">查看素材来源</a></sub>

## 在 Windows 上运行

在 Windows 11 上安装 Git 和 64 位 Python 3.11 或更新版本。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/SheldonPei/BoxLens.git
cd BoxLens
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m boxlens
```

启动后选择 **打开文件夹** 或 **打开 YAML** 导入数据集。以后可双击 `run-boxlens.cmd` 启动，也可以把数据集目录或 `data.yaml` 路径作为 `python -m boxlens` 的参数。

### 启用 AI 标注、训练和评估

在同一个虚拟环境中安装 CPU 版 PyTorch 与 AI 依赖。使用 CUDA 时，应按 [PyTorch 安装指南](https://pytorch.org/get-started/locally/) 选择适配驱动的 PyTorch 和 TorchVision 安装命令。

```powershell
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -e ".[ai]"
```

支持 Ultralytics YOLO Detection 的 `.pt` 和其导出的 `.onnx` 检测模型。AI 页可调整置信度、NMS IoU 和推理尺寸，预览每张图片的候选框，在类别映射中处理名称不同的类别。带固定输入尺寸的 ONNX 模型使用导出时的输入尺寸。PyTorch 检查点应来自自己的训练或可信来源。

## 功能一览

| 功能 | 操作 |
| --- | --- |
| **手工与 AI 标注** | 绘制和编辑检测框，或载入 `.pt` / `.onnx` 模型生成候选框，复核后写入。 |
| **质检与批量整理** | 找出缺失标签、异常标注和重复图片。预览批量修改，并从操作历史恢复就地写入的标签。 |
| **数据集划分** | 按比例、随机种子和分组拆分训练集、验证集与测试集，导出 YOLO 目录和划分清单。 |
| **本地模型训练** | 设置训练参数和运行设备，在任务中心查看进度并获取输出权重。 |
| **测试集评估** | 逐图核对真实标注、正确检出、误检和漏检，导出带框对照图与 CSV / JSON 报告。 |

## 使用流程

<details>
<summary>查看各环节的操作步骤</summary>

1. **打开数据集**。选择 `data.yaml`，或打开含 `images/` 和 `classes.txt` 的目录。没有标签的图片可直接绘制，首次保存会创建对应的标签文件。也可在「自定义数据路径」指定图片目录、标签目录和 TXT 或 YAML 类别表。
2. **手工标注**。选择图片和新框类别，在画布拖动绘框。关闭绘制模式可选框、拖动和调整四角。两侧面板可拖动、浮动或关闭，可在「面板」菜单重新打开。左下角「设置 → 标注与快捷键」可配置十字线、框宽、标签字号、前景背景颜色、不透明度和按键。
3. **数据质检**。导入时快速读取图片尺寸，完整性扫描会读取每张图片以发现损坏文件。区分缺失标签、空文件、异常行和已确认负样本。双击问题跳转到对应图片。可按需查找内容完全相同的重复图片并导出 CSV。
4. **批量删改**。可对整个数据集、标注页筛选结果或自选多个文件执行。打开「选择多个文件」可用 Ctrl 点选、Shift 连选和按搜索结果全选，空格勾选高亮行。预览核对方案后可导出副本或就地写回。类别重排等全局操作导出到副本。就地标签写入可从「操作历史」恢复。
5. **AI 标注**。导入模型、选一批图片或整个数据集，运行预测并复核候选框。可以勾选要写入的图片、排除单个候选框、调整类别映射。勾选追加可保留人工框并增加候选框。已确认负样本会保留。
6. **划分与导出**。按比例、随机种子和可选分组 CSV 导出。输出包含 `images/`、`labels/`、`data.yaml` 与 `split_manifest.csv`。导出完成后可直接选「用于训练」。
7. **模型训练**。选择含训练集和验证集的 `data.yaml`、本地可信 `.pt` 权重和输出目录。基础模式设置轮次、输入尺寸、批大小、运行设备等参数。高级模式提供优化器、学习率、权重衰减、早停、工作线程、随机种子和增强。训练启动后可继续浏览页面，任务中心可查看轮次、进度及结果。训练输出含 `weights/best.pt`、`weights/last.pt` 和 `results.csv`。
8. **测试集评估**。使用当前数据集的 `test` 划分、选择含 `test` 的 YAML，或打开单独的测试集文件夹，再导入本地 `.pt` 或 `.onnx` 检测模型。训练完成后可用「跑测试集」带入训练权重和 YAML。四格依次显示左上真实标注、右上正确检出、左下误检、右下漏检。支持筛选并导出逐图 PNG、`results.csv` 和 `summary.json`。默认按类别名称和匹配 IoU 比对，空标签与已确认负样本计为无目标，缺失标签默认跳过。

分组 CSV 示例。路径可在标注页查看，组内图片总是分到同一个集合。

```csv
path,group
train/camera-a/0001.jpg,video-a
train/camera-a/0002.jpg,video-a
train/camera-b/0001.jpg,video-b
```

</details>

## 权重仓库与应用更新

1. 在 GitHub 新建一个公开仓库，例如 `SheldonPei/BoxLens-Models`。在仓库的 **Releases → Draft a new release** 创建带版本标签的发布，例如 `v1.0.0`。
2. 把有权分发的 `.pt` / `.onnx` 文件拖到 Release 附件区域并发布。在发布说明里写出模型用途、训练类别、输入尺寸和许可证。应用通过 Release 附件读取文件名、大小与可用的 SHA-256。
3. 在 BoxLens 里打开「设置 → 常规 → 模型仓库」，填写 `SheldonPei/BoxLens-Models` 并保存。去「模型库」读取 Releases、下载模型，再从本地打开用于 AI 标注或训练。 [GitHub 发布操作](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

「设置 → 关于与更新」显示当前版本，默认检查 [BoxLens Releases](https://github.com/SheldonPei/BoxLens/releases)。如发现新版，可打开该版本的 Release 下载页。发布应用时，在 BoxLens 主仓库为相应提交创建标签（如 `v0.2.0`）和 Release，并按需上传 Windows 压缩包。只推送代码或标签不会显示为可下载的正式发布。

在「设置 → 常规」可开启或关闭 Windows 任务通知。系统可能因专注模式等原因隐藏通知，任务中心会保留本次运行的任务结果。

## 开发和构建

桌面界面使用 CustomTkinter 和 pywinstyles 适配 Windows 窗口外观。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\build-boxlens.ps1
```

标准目录包入口为 `dist/BoxLens/BoxLens.exe`。安装 AI 依赖后，运行 `.\build-boxlens.ps1 -IncludeAI` 可生成含推理与训练运行时的 `dist/ai/BoxLens/BoxLens.exe`，设备能力取决于所安装的 PyTorch 版本。移动时请保留对应的整个 `BoxLens` 目录。

[制作文档](docs/superpowers/specs/2026-12-08-visual-detection-toolkit-design.md) · [Apache 2.0 许可证](LICENSE)
