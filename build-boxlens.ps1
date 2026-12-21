param([switch]$IncludeAI)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw 'Create .venv and install BoxLens with the dev extra first.'
    }
    & npm.cmd --prefix desktop run build
    if ($LASTEXITCODE) { throw 'Install the desktop dependencies with npm --prefix desktop ci first.' }
    $Distribution = Join-Path $PSScriptRoot 'dist'
    $WorkerBuild = Join-Path $PSScriptRoot 'build/desktop-worker'
    $env:MPLBACKEND = 'Agg'
    $BuildArgs = @('-m', 'PyInstaller', '--noconfirm', '--console', '--onedir', '--name', 'boxlens-worker',
                   '--exclude-module', 'PyQt6', '--exclude-module', 'PySide6',
                   '--collect-data', 'imageio_ffmpeg')
    if ($IncludeAI) {
        $env:YOLO_OFFLINE = 'true'
        $env:YOLO_AUTOINSTALL = 'false'
        & $Python -c 'import ultralytics, onnx, onnxruntime, torchvision'
        if ($LASTEXITCODE) { throw 'Install the ai extra before using -IncludeAI.' }
        $VisionPackage = & $Python -c 'from importlib.util import find_spec; print(next(iter(find_spec("torchvision").submodule_search_locations)))'
        if ($LASTEXITCODE) { throw 'Could not locate the TorchVision package.' }
        # TorchVision loads its operators by filename, including the stable ABI Windows extensions.
        $VisionExtensions = '{0}/*.pyd:torchvision' -f $VisionPackage
        $OnnxLibraries = & $Python -c 'from importlib.util import find_spec; from pathlib import Path; print(Path(find_spec("onnx").origin).parents[1] / "onnx.libs")'
        if ($LASTEXITCODE) { throw 'Could not locate the ONNX package.' }
        if (Test-Path -LiteralPath $OnnxLibraries -PathType Container) {
            $BuildArgs += @('--add-binary', ('{0}/*.dll:onnx.libs' -f $OnnxLibraries))
        }
        $Distribution = Join-Path $Distribution 'ai'
        $WorkerBuild = Join-Path $WorkerBuild 'ai'
        $BuildArgs += @('--collect-data', 'ultralytics', '--collect-submodules', 'ultralytics',
                        '--hidden-import', 'onnxruntime', '--hidden-import', 'onnx',
                        '--copy-metadata', 'ultralytics', '--copy-metadata', 'onnx',
                        '--copy-metadata', 'onnxruntime', '--collect-binaries', 'torchvision',
                        '--add-binary', $VisionExtensions)
    } else {
        $BuildArgs += @('--exclude-module', 'ultralytics', '--exclude-module', 'torch',
                        '--exclude-module', 'onnxruntime', '--exclude-module', 'onnx', '--exclude-module', 'cv2',
                        '--exclude-module', 'numpy', '--exclude-module', 'matplotlib')
    }
    $WorkerOutput = Join-Path $WorkerBuild 'output'
    $BuildArgs += @('--workpath', (Join-Path $WorkerBuild 'work'), '--specpath', $WorkerBuild,
                    '--distpath', $WorkerOutput, 'boxlens/desktop.py')
    & $Python @BuildArgs
    if ($LASTEXITCODE) { throw "Build failed with exit code $LASTEXITCODE." }
    & npm.cmd --prefix desktop run package -- (Join-Path $WorkerOutput 'boxlens-worker') $Distribution
    if ($LASTEXITCODE) { throw 'Electron packaging failed.' }
} finally {
    Pop-Location
}
