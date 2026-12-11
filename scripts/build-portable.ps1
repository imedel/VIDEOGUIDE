param(
    [Parameter(Mandatory=$true)][string]$EngineDirectory,
    [ValidateSet("4b", "8b")][string]$Profile = "4b",
    [switch]$InventoryOnly
)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$enginePath = (Resolve-Path $EngineDirectory).Path
$required = @(
    'ffmpeg/ffmpeg.exe', 'ffmpeg/ffprobe.exe', 'ffmpeg/ffplay.exe',
    'whisper/whisper-cli.exe', 'whisper/large-v3-turbo.bin',
    'ocr/tesseract.exe', 'ocr/tessdata/spa.traineddata', 'ocr/tessdata/eng.traineddata',
    'vision/llama-mtmd-cli.exe', "vision/$Profile/model.gguf", "vision/$Profile/mmproj.gguf",
    'licenses/components.json'
)
foreach ($relative in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $enginePath $relative) -PathType Leaf)) {
        throw "Falta el componente $relative"
    }
}
$officePaths = @('office/App/libreoffice/program/soffice.exe', 'office/program/soffice.exe')
if (-not ($officePaths | Where-Object { Test-Path -LiteralPath (Join-Path $enginePath $_) })) {
    throw 'Falta LibreOffice en la carpeta office.'
}
$inventory = Get-Content -Raw (Join-Path $enginePath 'licenses/components.json') | ConvertFrom-Json
foreach ($component in @('ffmpeg', 'whisper', 'ocr', 'vision', 'office', 'fonts')) {
    $record = $inventory.$component
    if (-not ($record.version -and $record.source -and $record.license -and $record.notice)) {
        throw "Registra versión, fuente, licencia y aviso de $component en licenses/components.json."
    }
    $noticePath = Join-Path (Join-Path $enginePath 'licenses') $record.notice
    if (-not (Test-Path -LiteralPath $noticePath -PathType Leaf)) {
        throw "No se encontró el aviso de licencia para $component."
    }
}
python -m pip install -r requirements.txt -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias de compilación.' }
python -m PyInstaller --clean --noconfirm --onedir --windowed --name VideoAGuia --additional-hooks-dir scripts app.py
if ($LASTEXITCODE -ne 0) { throw 'Falló PyInstaller.' }
$dist = 'dist/VideoAGuia'
Copy-Item -LiteralPath $enginePath -Destination (Join-Path $dist 'engines') -Recurse
Copy-Item README.md, LICENSE -Destination $dist
if ($InventoryOnly) {
    python scripts/archive.py $dist
} else {
    python scripts/archive.py $dist "dist/VideoAGuia-Windows-x64-$Profile.zip"
}
if ($LASTEXITCODE -ne 0) { throw 'Falló la creación del ZIP.' }
