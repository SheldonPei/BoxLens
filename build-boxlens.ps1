param([switch]$IncludeAI)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw 'Create .venv and install BoxLens with the dev extra first.'
    }
    $Distribution = 'dist'
    $BuildArgs = @('-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir', '--name', 'BoxLens',
                   '--collect-data', 'customtkinter', '--collect-data', 'imageio_ffmpeg',
                   '--hidden-import', 'pystray._win32')
    if ($IncludeAI) {
        $env:YOLO_OFFLINE = 'true'
        $env:YOLO_AUTOINSTALL = 'false'
        & $Python -c 'import ultralytics, onnx, onnxruntime, torchvision'
        if ($LASTEXITCODE) { throw 'Install the ai extra before using -IncludeAI.' }
        $VisionPackage = & $Python -c 'from importlib.util import find_spec; print(next(iter(find_spec("torchvision").submodule_search_locations)))'
        if ($LASTEXITCODE) { throw 'Could not locate the TorchVision package.' }
        # TorchVision loads its operators by filename, including the stable ABI Windows extensions.
        $VisionExtensions = '{0}/*.pyd:torchvision' -f $VisionPackage
        $Distribution = 'dist/ai'
        $BuildArgs += @('--collect-data', 'ultralytics', '--collect-submodules', 'ultralytics',
                        '--hidden-import', 'onnxruntime', '--hidden-import', 'onnx',
                        '--copy-metadata', 'onnxruntime', '--collect-binaries', 'torchvision',
                        '--add-binary', $VisionExtensions)
    } else {
        $BuildArgs += @('--exclude-module', 'ultralytics', '--exclude-module', 'torch',
                        '--exclude-module', 'onnxruntime', '--exclude-module', 'onnx')
    }
    $BuildArgs += @('--distpath', $Distribution, 'boxlens/__main__.py')
    & $Python @BuildArgs
    if ($LASTEXITCODE) { throw "Build failed with exit code $LASTEXITCODE." }
    Write-Output "$Distribution/BoxLens/BoxLens.exe"
} finally {
    Pop-Location
}
