<p align="center">
  <strong>简体中文</strong> · <a href="docs/README.en.md">English</a> · <a href="docs/README.zh-TW.md">繁體中文</a>
</p>

<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/boxlens-cover-dark.webp">
    <img src="docs/assets/boxlens-cover.webp" alt="框镜 BoxLens" width="1600">
  </picture>
</h1>

<p align="center">
  <strong>从标注到评估的本地 YOLO 目标检测工作台</strong>
</p>

<p align="center">
  <a href="#在-windows-上运行"><img src="docs/assets/badge-windows.webp" alt="Windows 11" height="30"></a>&nbsp;<a href="#在-windows-上运行"><img src="docs/assets/badge-python.webp" alt="Python 3.11+" height="30"></a>
  <a href="#启用-ai-标注训练和评估"><img src="docs/assets/badge-models.webp" alt="PT / ONNX" height="30"></a>&nbsp;<a href="LICENSE"><img src="docs/assets/badge-license.webp" alt="Apache-2.0" height="30"></a>
</p>

<p align="center">
  <strong><a href="#在-windows-上运行">⚡ 快速开始</a></strong> ·
  <a href="#界面预览">▶ 界面演示</a> ·
  <a href="#功能一览">▦ 功能一览</a> ·
  <a href="https://github.com/SheldonPei/BoxLens/issues">↗ 反馈</a>
</p>

## 界面预览

在首页打开内置齿轮示例，即可查看和编辑随示例提供的 YOLO 标签。

| 工作台首页 | 手工标注 |
| :---: | :---: |
| [<img src="docs/assets/boxlens-desktop.webp" alt="Vue 和 Electron 工作台首页，右侧显示齿轮检测示例" width="420">](docs/assets/boxlens-desktop.webp) | [<img src="docs/assets/boxlens-desktop-annotation.webp" alt="手工标注工作台，画布上可编辑齿轮检测框" width="420">](docs/assets/boxlens-desktop-annotation.webp) |

<sub>点击截图查看原图。<a href="https://commons.wikimedia.org/wiki/File:Gears-686316.jpg">齿轮素材 · TheDigitalArtist / CC0</a></sub>

## 在 Windows 上运行

在 Windows 11 上安装 Git、64 位 Python 3.11 或更新版本，以及 Node.js 22.12 或更新版本。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/SheldonPei/BoxLens.git
cd BoxLens
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix desktop ci
npm.cmd --prefix desktop run build
.\.venv\Scripts\python.exe -m boxlens
```

> [!TIP]
> 已有 `data.yaml` 就选 **打开 YAML**。从零开始时，点 **新建**，选择图片并逐行填写类别。也可以打开已有 `images/` 和 `classes.txt` 的目录。

以后可双击 `run-boxlens.cmd` 启动，也可以把数据集目录或 `data.yaml` 路径作为 `python -m boxlens` 的参数。

### 启用 AI 标注、训练和评估

在同一个虚拟环境中安装 CPU 版 PyTorch 与 AI 依赖。使用 CUDA 时，应按 [PyTorch 安装指南](https://pytorch.org/get-started/locally/) 选择适配驱动的 PyTorch 和 TorchVision 安装命令。

```powershell
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -e ".[ai]"
```

支持 Ultralytics YOLO Detection 的 `.pt` 和其导出的 `.onnx` 检测模型。AI 页可调整置信度、NMS IoU 和推理尺寸，预览每张图片的候选框，在类别映射中处理名称不同的类别。带固定输入尺寸的 ONNX 模型使用导出时的输入尺寸。PyTorch 检查点应来自自己的训练或可信来源。

打开「模型 → 模型识别」，选择可信的 YOLO 检测或分割 `.pt` 权重。无需打开数据集，即可批量识别图片，或预览本地视频、默认摄像头、主显示器和 RTSP/HTTP(S) 视频流。实时页面并排显示原画和最近识别结果，本地视频按原时间轴播放。图片结果可按文件名、类别与状态筛选，双击可查看大图。识别时可查看目标数、耗时和吞吐，并随时停止。设备选 `auto` 时，有可用 CUDA 就使用 NVIDIA GPU。选择 `cuda:0` 需要在 BoxLens 的运行环境安装 CUDA 版 PyTorch 和 TorchVision。

## 功能一览

| 环节 | 可以做什么 | 产物 |
| :--- | :--- | :--- |
| **视频截帧** | 批量导入视频，按秒或按帧采样 | JPG / PNG 图片 |
| **标注** | 手工画框，或复核 `.pt` / `.onnx` 模型生成的候选框 | YOLO 标签 `.txt` |
| **质检** | 查缺标、异常行和重复图片；通过 SHA-256、感知哈希、SSIM 或颜色直方图检测相似图片 | 质检 CSV、可恢复的标签改动 |
| **划分** | 按比例、随机种子和分组划分 train / val / test | `data.yaml` 和 `split_manifest.csv` |
| **训练** | 配置设备、轮次与超参数，从任务中心跟踪运行 | `best.pt`、`last.pt`、`results.csv` |
| **模型识别** | 试跑 YOLO 检测和分割权重 | 图片结果、实时预览与统计 |
| **评估** | 查看四宫格，筛选误检或漏检 | 逐图对照 PNG、CSV / JSON 报告 |

## 使用流程

从视频开始时，打开侧栏「数据集 → 视频截帧」。添加视频或文件夹（会搜索子文件夹），设置采样间隔、图片格式和输出目录，再点「开始截帧」。不必先打开数据集。可在队列中查看逐个视频的状态，取消后已写完的图片会保留。导出的图片可以用「新建」加入标注数据集。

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

- 用「去标注」修正错例，再点「返回评估」继续浏览原筛选结果。重新运行可按修改后的标签更新指标。
- 「类别指标」展示每类查准率、召回率和 AP。配置里可选第二个模型，在同一测试集上对比两组指标，并导出两份报告及 `comparison.csv`。
- 「训练历史」读取所选输出目录下的 BoxLens 运行记录。中断的运行可从仍包含优化器状态的 `last.pt` 续训。训练结果和历史记录都可导出固定输入尺寸的 ONNX。
- 「数据质检 → 相似度检测」可选择 SHA-256 精确重复、pHash 感知哈希、SSIM 结构相似度或颜色直方图，并调整匹配阈值。精确匹配适合找文件副本，pHash 适合发现缩放或轻微变化，SSIM 比较结构，颜色直方图比较色彩分布。结果可直接跳转到标注页查看图片。
- 划分时可开启「按类别分层」，有分组 CSV 时会保持组内图片在同一集合。生成预览后，用「检查跨集近重复」定位跨集合的相似图片。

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

「设置 → 关于与更新」显示当前版本，默认检查 [BoxLens Releases](https://github.com/SheldonPei/BoxLens/releases)。如发现新版，可打开该版本的 Release 下载页。发布应用时，在 BoxLens 主仓库为相应提交创建标签（如 `v0.4.0`）和 Release，并按需上传 Windows 压缩包。只推送代码或标签不会显示为可下载的正式发布。

在「设置 → 常规」可开启或关闭 Windows 任务通知。系统可能因专注模式等原因隐藏通知，任务中心会保留本次运行的任务结果。

## 开发和构建

桌面界面使用 Vue + Electron，通过标准输入和输出调用本地 Python 工作进程。运行 `npm.cmd --prefix desktop run dev` 可启动支持界面热更新的开发窗口。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,legacy]"
.\.venv\Scripts\python.exe -m pytest -q
.\build-boxlens.ps1
```

x64 目录包入口为 `dist/BoxLens-win32-x64/BoxLens.exe`。安装 AI 依赖后，运行 `.\build-boxlens.ps1 -IncludeAI` 可将推理与训练运行时打包到 `dist/ai/BoxLens-win32-x64`，设备能力取决于所安装的 PyTorch 版本。移动时请保留整个目录。旧版 Qt 界面可在安装 `.[legacy]` 后使用 `python -m boxlens --qt` 启动。

[制作文档](docs/superpowers/specs/2026-12-08-visual-detection-toolkit-design.md) · [Apache 2.0 许可证](LICENSE)
