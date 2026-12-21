<p align="center">
  <a href="../README.md">简体中文</a> · <a href="README.en.md">English</a> · <strong>繁體中文</strong>
</p>

<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/boxlens-cover-dark.webp">
    <img src="assets/boxlens-cover.webp" alt="框鏡 BoxLens" width="1600">
  </picture>
</h1>

<p align="center">
  <strong>從標註到評估的本機 YOLO 物件偵測工作台</strong>
</p>

<p align="center">
  <a href="#快速開始"><img src="assets/badge-windows.webp" alt="Windows 11" height="30"></a>&nbsp;<a href="#快速開始"><img src="assets/badge-python.webp" alt="Python 3.11+" height="30"></a>
  <a href="#啟用-ai-工具"><img src="assets/badge-models.webp" alt="PT / ONNX" height="30"></a>&nbsp;<a href="../LICENSE"><img src="assets/badge-license.webp" alt="Apache-2.0" height="30"></a>
</p>

<p align="center">
  <strong><a href="#快速開始">⚡ 快速開始</a></strong> ·
  <a href="#介面預覽">▶ 介面展示</a> ·
  <a href="#功能一覽">▦ 功能一覽</a> ·
  <a href="https://github.com/SheldonPei/BoxLens/issues">↗ 回報問題</a>
</p>

## 介面預覽

| 工作台首頁 | 手動標註 |
| :---: | :---: |
| [<img src="assets/boxlens-desktop.webp" alt="Vue 和 Electron 工作台首頁，右側顯示齒輪偵測範例" width="420">](assets/boxlens-desktop.webp) | [<img src="assets/boxlens-desktop-annotation.webp" alt="手動標註工作台，可在畫布上編輯齒輪的偵測框" width="420">](assets/boxlens-desktop-annotation.webp) |

<sub>點選截圖可查看原始尺寸。<a href="https://commons.wikimedia.org/wiki/File:Gears-686316.jpg">齒輪素材 · TheDigitalArtist / CC0</a></sub>

## 快速開始

在 Windows 11 安裝 Git、64 位元 Python 3.11 或更新版本，以及 Node.js 22.12 或更新版本，並在 PowerShell 執行下列指令。

```powershell
git clone https://github.com/SheldonPei/BoxLens.git
cd BoxLens
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
npm.cmd --prefix desktop ci
npm.cmd --prefix desktop run build
.\.venv\Scripts\python.exe -m boxlens
```

BoxLens 桌面選單使用簡體中文，下文括號中是介面顯示的名稱。

> [!TIP]
> 已有 `data.yaml` 可選 **開啟 YAML（打开 YAML）**。從零開始時，選 **新增（新建）**，選取影像並逐行輸入類別。也可開啟已有 `images/` 和 `classes.txt` 的資料夾。

之後可按兩下 `run-boxlens.cmd` 啟動，也可以將資料集資料夾或 `data.yaml` 路徑傳給 `python -m boxlens`。

### 啟用 AI 工具

在同一個虛擬環境安裝 CPU 版 PyTorch、TorchVision 與 BoxLens 的 AI 相依套件。若使用 CUDA，請選擇符合驅動程式的 PyTorch 和 TorchVision 安裝指令。 [PyTorch 安裝指南](https://pytorch.org/get-started/locally/)

```powershell
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -e ".[ai]"
```

支援 Ultralytics YOLO 物件偵測權重（`.pt`）與匯出的 ONNX 偵測模型（`.onnx`）。在 AI 標註頁可調整信賴度、NMS IoU 和輸入尺寸，逐張檢查候選框，並對應不同的類別名稱。固定輸入尺寸的 ONNX 模型會使用匯出時的尺寸。請使用自行訓練或可信來源的 PyTorch 權重。

開啟「模型 → 模型辨識（模型识别）」，選擇可信的 YOLO 偵測或分割 `.pt` 權重。無須開啟資料集，即可批次辨識影像，或預覽本機影片、預設攝影機、主顯示器與 RTSP/HTTP(S) 串流。可按檔名、類別及狀態篩選影像結果，按兩下即可放大檢視。辨識時可查看物件數、耗時和處理速度。

## 功能一覽

| 階段 | 可以做什麼 | 輸出 |
| :--- | :--- | :--- |
| **影片擷取** | 批次匯入影片，按秒數或影格數取樣 | JPG / PNG 影像 |
| **標註** | 手動畫框，或複核 `.pt` / `.onnx` 模型產生的候選框 | YOLO 標籤 `.txt` |
| **品質檢查** | 找出缺失標籤、異常列、完全重複及視覺相似影像 | 品質報告 CSV、可還原的標籤變更 |
| **切分** | 按比例、隨機種子和群組切分 train / val / test | `data.yaml` 與 `split_manifest.csv` |
| **訓練** | 設定裝置、訓練輪數與超參數，從任務中心追蹤進度 | `best.pt`、`last.pt`、`results.csv` |
| **評估** | 查看四宮格，可篩選誤判或漏檢 | 逐張對照 PNG、CSV / JSON 報告 |

## 使用流程

若要從影片開始，開啟側欄的「資料集 → 影片擷取（数据集 → 视频截帧）」。加入影片或資料夾（包括子資料夾），設定取樣間隔與影像格式，選取輸出資料夾，再按「開始截幀（开始截帧）」。無須先開啟資料集。佇列會顯示每部影片的狀態，取消後會保留已寫入的影像。匯出的影像可透過「新建」加入標註資料集。

<details>
<summary>展開各環節的操作步驟</summary>

1. **開啟資料集。** 選擇 `data.yaml` 或含 `images/` 與 `classes.txt` 的資料夾。沒有標籤的影像可以直接畫框並在儲存時建立標籤檔。也可以在「自訂路徑（自定义路径）」指定影像資料夾、標籤資料夾與 TXT 或 YAML 類別清單。
2. **手動標註。** 選取影像和新框類別，在畫布上拖曳畫框。切換至選取模式後，可移動框或拖曳四角調整大小。兩側面板可拖曳、浮動、關閉或透過「面板」選單重新開啟。在「設定 → 標註與快速鍵（设置 → 标注与快捷键）」可調整十字線、框線寬度、標籤字級與顏色、不透明度和按鍵。
3. **檢查資料品質。** 匯入時會快速讀取影像尺寸，完整性掃描則逐張找出損壞的影像。可區分缺失標籤、空白檔案、異常列和已確認的負樣本。按兩下問題可開啟對應影像，也可以掃描內容完全相同的影像並匯出 CSV。
4. **批次編輯。** 可對整個資料集、標註頁的篩選結果或自行選取的檔案執行。在「選擇多個檔案（选择多个文件）」可用 Ctrl 逐一選取、Shift 選取區段、空白鍵切換反白列的勾選狀態，也可選取所有搜尋結果。預覽後可匯出副本或覆寫標籤。類別重排等全域操作會匯出成副本，覆寫標籤可從「操作歷程（操作历史）」還原。
5. **AI 標註。** 匯入模型後，對部分影像或整個資料集執行預測，再複核候選框。可以指定要寫入的影像、排除個別候選框並調整類別對應。附加模式會保留手動框並加入候選框，已確認的負樣本也會保留。
6. **切分與匯出。** 指定比例、隨機種子和選用的群組 CSV。輸出包含 `images/`、`labels/`、`data.yaml` 與 `split_manifest.csv`。匯出後可選「用於訓練（用于训练）」將資料集帶入訓練頁。
7. **訓練模型。** 選擇包含訓練集與驗證集的 `data.yaml`、本機可信的 `.pt` 權重和輸出資料夾。基本模式可設定輪數、輸入尺寸、批次大小、裝置等參數。進階模式可調整最佳化器、學習率、權重衰減、提前停止、背景執行緒、隨機種子及資料增強。訓練時可繼續瀏覽其他頁面，並在「任務中心（任务中心）」查看進度與結果。輸出包含 `weights/best.pt`、`weights/last.pt` 與 `results.csv`。
8. **評估測試集。** 使用目前資料集的 `test` 切分、含 `test` 的 YAML，或單獨的測試資料夾。載入本機 `.pt` 或 `.onnx` 偵測模型，或在訓練完成後選「執行測試集（跑测试集）」帶入訓練權重和 YAML。四宮格從左上依序顯示真實標註、正確偵測、誤判與漏檢。可匯出逐張 PNG、`results.csv` 和 `summary.json`。預設按類別名稱與比對 IoU 配對，空白標籤與已確認的負樣本視為無物件，缺失標籤的影像預設略過。

群組 CSV 可讓同一群組的影像留在同一個切分。請使用標註頁顯示的路徑。

```csv
path,group
train/camera-a/0001.jpg,video-a
train/camera-a/0002.jpg,video-a
train/camera-b/0001.jpg,video-b
```

</details>

- 在測試集評估中，選「前往標註（去标注）」可修正錯例，選「返回評估（返回评估）」可回到原影像與篩選條件。修正標籤後可重新執行評估。
- 類別指標包含精確率、召回率、AP50 與 AP50–95。選擇第二個模型可用同一批測試影像對照，並匯出兩份報告及 `comparison.csv`。
- 「相似度檢測」可用 SHA-256 找出完全相同的副本、用 pHash 找出縮放或輕微變更的影像、用 SSIM 比較結構，或用色彩直方圖比較色彩分布。可調整門檻，並直接跳至標註頁查看結果。
- 「訓練記錄（训练历史）」可讀取輸出資料夾中的訓練記錄。若中斷時保存的 `last.pt` 內仍有最佳化器狀態，即可接續訓練。訓練結果與記錄皆可匯出固定輸入尺寸的 ONNX。
- 「依類別分層（按类别分层）」可在保留 CSV 群組的同時平衡類別覆蓋。產生預覽後，可選「檢查跨集近重複（检查跨集近重复）」找出分到不同集合的相似影像。

## 權重儲存庫與應用程式更新

1. 在 GitHub 建立公開儲存庫，例如 `SheldonPei/BoxLens-Models`。使用 **Releases → Draft a new release** 建立版本標籤，例如 `v1.0.0`。
2. 上傳有權散布的 `.pt` / `.onnx` 檔案。在發行說明列出模型用途、訓練類別、輸入尺寸與授權。BoxLens 會讀取附件檔名、大小與可用的 SHA-256。
3. 在 BoxLens 開啟「設定 → 一般 → 模型儲存庫（设置 → 常规 → 模型仓库）」，填入自己的儲存庫並儲存。前往「模型庫（模型库）」讀取 Releases、下載模型，再從本機開啟以進行 AI 標註或訓練。 [GitHub 發行指南](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

「設定 → 關於與更新（设置 → 关于与更新）」會顯示目前版本，並預設檢查 BoxLens Releases。發行應用程式更新時，請建立對應版本標籤的 GitHub Release，可附上 Windows ZIP 套件。 [BoxLens Releases](https://github.com/SheldonPei/BoxLens/releases)

可在「設定 → 一般（设置 → 常规）」開啟或關閉 Windows 任務通知。即使 Windows 專注模式隱藏通知，結果仍可在任務中心查看。

## 開發與建置

桌面介面使用 Vue + Electron，透過標準輸入和輸出呼叫本機 Python 工作程序。執行 `npm.cmd --prefix desktop run dev` 可開啟支援介面熱更新的開發視窗。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,legacy]"
.\.venv\Scripts\python.exe -m pytest -q
.\build-boxlens.ps1
```

x64 套件的執行檔為 `dist/BoxLens-win32-x64/BoxLens.exe`。安裝 AI 相依套件後，執行 `.\build-boxlens.ps1 -IncludeAI` 可將推論與訓練執行環境打包到 `dist/ai/BoxLens-win32-x64`。裝置支援取決於安裝的 PyTorch 版本。移動時請保留整個資料夾。安裝 `.[legacy]` 後可用 `python -m boxlens --qt` 開啟舊版 Qt 介面。

[簡體中文設計文件](superpowers/specs/2026-12-08-visual-detection-toolkit-design.md) · [Apache 2.0 授權](../LICENSE)
