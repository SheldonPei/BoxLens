param([switch]$IncludeAI)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $Python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        throw 'Create .venv and install BoxLens with the dev extra first.'
    }
    $Distribution = 'dist'
    $BuildArgs = @('-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir', '--name', 'BoxLens')
    if ($IncludeAI) {
        $env:YOLO_OFFLINE = 'true'
        $env:YOLO_AUTOINSTALL = 'false'
        & $Python -c 'import ultralytics, onnx, onnxruntime'
        if ($LASTEXITCODE) { throw 'Install the ai extra before using -IncludeAI.' }
        $Distribution = 'dist/ai'
        $BuildArgs += @('--collect-data', 'ultralytics', '--collect-submodules', 'ultralytics',
                        '--hidden-import', 'onnxruntime', '--hidden-import', 'onnx')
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
