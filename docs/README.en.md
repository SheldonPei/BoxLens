<p align="center">
  <a href="../README.md">简体中文</a> · <strong>English</strong> · <a href="README.zh-TW.md">繁體中文</a>
</p>

<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/boxlens-cover-dark.webp">
    <img src="assets/boxlens-cover.webp" alt="BoxLens" width="1600">
  </picture>
</h1>

<p align="center">
  <strong>A local YOLO workbench for object detection, from annotation to evaluation</strong>
</p>

<p align="center">
  <a href="#quick-start"><img src="assets/badge-windows.webp" alt="Windows 11" height="30"></a>&nbsp;<a href="#quick-start"><img src="assets/badge-python.webp" alt="Python 3.11+" height="30"></a>
  <a href="#set-up-the-ai-tools"><img src="assets/badge-models.webp" alt="PT / ONNX" height="30"></a>&nbsp;<a href="../LICENSE"><img src="assets/badge-license.webp" alt="Apache-2.0" height="30"></a>
</p>

<p align="center">
  <strong><a href="#quick-start">⚡ Quick start</a></strong> ·
  <a href="#screenshots">▶ Screenshots</a> ·
  <a href="#capabilities">▦ Capabilities</a> ·
  <a href="https://github.com/SheldonPei/BoxLens/issues">↗ Feedback</a>
</p>

## Screenshots

| Workbench home | Annotation workspace |
| :---: | :---: |
| [<img src="assets/boxlens-desktop.webp" alt="Vue and Electron workbench home with a sample gear dataset" width="420">](assets/boxlens-desktop.webp) | [<img src="assets/boxlens-desktop-annotation.webp" alt="Manual annotation workspace with editable bounding boxes around gears" width="420">](assets/boxlens-desktop-annotation.webp) |

<sub>Select a screenshot to see it at full size. <a href="https://commons.wikimedia.org/wiki/File:Gears-686316.jpg">Gear artwork by TheDigitalArtist / CC0</a></sub>

## Quick start

On Windows 11, install Git, 64-bit Python 3.11 or later, and Node.js 22.12 or later. Run these commands in PowerShell.

```powershell
git clone https://github.com/SheldonPei/BoxLens.git
cd BoxLens
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix desktop ci
npm.cmd --prefix desktop run build
.\.venv\Scripts\python.exe -m boxlens
```

BoxLens uses Simplified Chinese in its desktop menus. The labels below match what you see in the app.

> [!TIP]
> Choose **Open YAML (打开 YAML)** for an existing `data.yaml`. To start a dataset, select **New (新建)**, pick the images, and enter one class per line. You can also open a folder containing `images/` and `classes.txt`.

For later launches, double-click `run-boxlens.cmd` or pass the dataset folder or `data.yaml` path to `python -m boxlens`.

### Set up the AI tools

Install the CPU builds of PyTorch and TorchVision and the BoxLens AI dependencies into the same virtual environment. For CUDA, use the PyTorch and TorchVision commands that match your driver. [PyTorch installation guide](https://pytorch.org/get-started/locally/)

```powershell
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -e ".[ai]"
```

BoxLens supports Ultralytics YOLO detection checkpoints (`.pt`) and exported ONNX detection models (`.onnx`). In AI Annotation, you can adjust confidence, NMS IoU, and input size, review proposals per image, and match classes with different names. Fixed-shape ONNX models use the input size set at export. Use PyTorch checkpoints from your own training or a source you trust.

Open **Model → Model Recognition (模型 → 模型识别)** and select a trusted YOLO detection or segmentation `.pt` checkpoint. You can run batches of images or preview results from a local video, the default camera, the primary display, or an RTSP/HTTP(S) stream without opening a dataset. Filter image results by filename, class, or status and double-click a result to enlarge it. Check counts, latency, and throughput as the job runs.

## Capabilities

| Stage | What you can do | Output |
| :--- | :--- | :--- |
| **Extract video frames** | Import videos in bulk and sample by time or frame count | JPG / PNG images |
| **Annotate** | Draw boxes or review proposals from a `.pt` or `.onnx` model | YOLO `.txt` labels |
| **Audit** | Find missing labels, malformed rows, exact duplicates, and visually similar images | CSV audit report and reversible label edits |
| **Split** | Create train, val, and test sets by ratio, seed, and group | `data.yaml` and `split_manifest.csv` |
| **Train** | Set the device, epochs, and hyperparameters. Follow the run in Task Center | `best.pt`, `last.pt`, and `results.csv` |
| **Evaluate** | Compare four views and filter for false positives or negatives | Per-image PNGs and CSV / JSON reports |

## Workflow

To start from video, open **Dataset → Video Frames (数据集 → 视频截帧)**. Add files or a folder (including its subfolders), set the sampling interval and image format, choose an output folder, and select **Start (开始截帧)**. You can do this before opening a dataset. The queue shows each video’s status. Canceling keeps any fully written images, which you can add to a dataset with **New (新建)**.

<details>
<summary>Open the step-by-step guide</summary>

1. **Open a dataset.** Select `data.yaml` or a folder containing `images/` and `classes.txt`. You can draw boxes on unlabeled images and create their label files when saving. Under **Custom Paths (自定义路径)**, you can specify separate image and label folders and a TXT or YAML class list.
2. **Annotate manually.** Select an image and class, then drag to draw a box. Switch to selection mode to move a box or resize it at a corner. You can move, float, close, or reopen side panels from **Panels (面板)**. Set the crosshair, box width, label typography and colors, opacity, and shortcuts under **Settings → Annotation & Shortcuts (设置 → 标注与快捷键)**.
3. **Audit the dataset.** Import reads image dimensions quickly. A full integrity scan reads every image to find corrupt files. The audit distinguishes missing labels, empty files, malformed rows, and confirmed negatives. Double-click an issue to open the corresponding image. You can scan for exact duplicates and export findings to CSV.
4. **Edit in bulk.** Apply changes to the full dataset, filtered annotation results, or a custom selection. In **Select Multiple Files (选择多个文件)**, Ctrl selects individual items, Shift selects a range, and Space toggles highlighted rows. Preview changes, then export a copy or write labels in place. Global changes such as reordering classes export to a copy. Use **Operation History (操作历史)** to restore in-place label edits.
5. **Annotate with AI.** Load a model, choose a subset or the whole dataset, and review predicted boxes. Select which images to write, exclude individual boxes, and adjust class mapping. Append mode keeps manual boxes alongside proposals. Confirmed negatives are preserved.
6. **Split and export.** Set the ratios and seed, and optionally supply a group CSV. The export contains `images/`, `labels/`, `data.yaml`, and `split_manifest.csv`. Use **Train on Export (用于训练)** to open the export in the training view.
7. **Train a model.** Select a `data.yaml` with train and validation sets, trusted local `.pt` weights, and an output folder. Set epochs, image size, batch size, and device in basic mode. Advanced mode exposes the optimizer, learning rate, weight decay, early stopping, workers, random seed, and augmentation. Follow progress and results in **Task Center (任务中心)**. The run writes `weights/best.pt`, `weights/last.pt`, and `results.csv`.
8. **Evaluate a test set.** Use the current dataset's `test` split, a YAML file containing `test`, or a standalone test folder. Load a local `.pt` or `.onnx` model, or choose **Run Test Set (跑测试集)** after training to carry over the weights and YAML. The four panels show ground truth, true positives, false positives, and false negatives in reading order. Export per-image PNGs, `results.csv`, and `summary.json`. Matching uses class names and an IoU threshold by default. Empty labels and confirmed negatives count as background. Images with missing labels are skipped by default.

The group CSV keeps images from the same group in one split. Use the paths shown in the annotation workspace.

```csv
path,group
train/camera-a/0001.jpg,video-a
train/camera-a/0002.jpg,video-a
train/camera-b/0001.jpg,video-b
```

</details>

- In test-set evaluation, **Go to Annotation (去标注)** opens the selected error for editing. **Back to Evaluation (返回评估)** restores the selected image and filter. Run evaluation again after correcting the labels.
- Class metrics include precision, recall, AP50, and AP50–95. Select a second model to evaluate the same test images and export both reports with `comparison.csv`.
- **Similarity Detection (相似度检测)** can find exact copies with SHA-256, resized or lightly changed images with pHash, structural similarity with SSIM, or similar color distributions with color histograms. Adjust the threshold and open results directly in the annotation page.
- Use **Training History (训练历史)** to reopen runs from an output folder. An interrupted run can resume from a `last.pt` that still has optimizer state. The current run and training history both support fixed-size ONNX export.
- **Stratify by Class (按类别分层)** balances class coverage while keeping CSV groups together. Use **Check Cross-Split Near Duplicates (检查跨集近重复)** after generating the split preview.

## Model repositories and app updates

1. Create a public GitHub repository such as `SheldonPei/BoxLens-Models`. Choose **Releases → Draft a new release** and create a version tag such as `v1.0.0`.
2. Attach the `.pt` and `.onnx` files you have permission to distribute. Include the model's purpose, training classes, input size, and license in the release notes. BoxLens reads the attachment name, size, and SHA-256 when available.
3. In BoxLens, open **Settings → General → Model Repository (设置 → 常规 → 模型仓库)**, enter your repository, and save. In **Model Library (模型库)**, load releases, download a model, and open it locally for AI annotation or training. [GitHub release guide](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

**Settings → About and Updates (设置 → 关于与更新)** shows the installed version and checks the BoxLens releases by default. To distribute an app update, make a GitHub Release for the version tag and attach a Windows ZIP if available. [BoxLens Releases](https://github.com/SheldonPei/BoxLens/releases)

Toggle Windows task notifications under **Settings → General (设置 → 常规)**. Run results remain available in Task Center when Windows Focus suppresses a notification.

## Development and builds

The desktop interface uses Vue and Electron. It talks to a local Python worker over standard input and output. Run `npm.cmd --prefix desktop run dev` to open a development window with hot reload.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,legacy]"
.\.venv\Scripts\python.exe -m pytest -q
.\build-boxlens.ps1
```

The x64 build entry point is `dist/BoxLens-win32-x64/BoxLens.exe`. With the AI dependencies installed, run `.\build-boxlens.ps1 -IncludeAI` to bundle inference and training runtimes into `dist/ai/BoxLens-win32-x64`. Device support depends on the installed PyTorch version. Keep the full directory together when moving the build. To open the previous Qt interface, install `.[legacy]` and run `python -m boxlens --qt`.

[Design notes in Simplified Chinese](superpowers/specs/2026-12-08-visual-detection-toolkit-design.md) · [Apache 2.0 license](../LICENSE)
