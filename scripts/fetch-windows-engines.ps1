param([Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath($Destination)
New-Item -ItemType Directory -Force $root | Out-Null
$staging = Join-Path ([System.IO.Path]::GetTempPath()) ("videoguide-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $staging | Out-Null
$curl = (Get-Command curl.exe).Source
$sevenZip = Join-Path $env:ProgramFiles '7-Zip/7z.exe'

function Get-Asset($Url, $Path, $Sha256 = '') {
    New-Item -ItemType Directory -Force (Split-Path -Parent $Path) | Out-Null
    Write-Host "Descargando $(Split-Path -Leaf $Path)"
    $requestUrl = $Url
    if ($Url.StartsWith('https://huggingface.co/')) {
        $requestUrl = "${Url}?download=true"
    }
    & $curl -fLsS --retry 3 --retry-all-errors --connect-timeout 25 --speed-limit 32768 --speed-time 30 --max-time 180 -o $Path $requestUrl
    if ($LASTEXITCODE -ne 0) { throw "Falló la descarga de $Url." }
    if ($Sha256 -and (Get-FileHash $Path -Algorithm SHA256).Hash -ne $Sha256) {
        throw "SHA-256 inesperado para $Path."
    }
}

function Expand-Asset($Archive, $Directory) {
    & $sevenZip x $Archive "-o$Directory" -y | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "No se pudo extraer $Archive." }
}

function Copy-BinaryFolder($Expanded, $Executable, $Output) {
    $bin = Get-ChildItem -LiteralPath $Expanded -Filter $Executable -Recurse -File |
        Select-Object -First 1
    if (-not $bin) { throw "No está $Executable en $Expanded." }
    New-Item -ItemType Directory -Force $Output | Out-Null
    Copy-Item -Path (Join-Path $bin.Directory.FullName '*') -Destination $Output -Recurse
}

try {
    $licenses = Join-Path $root 'licenses'
    $ffmpeg = Join-Path $root 'ffmpeg'
    $whisper = Join-Path $root 'whisper'
    $ocr = Join-Path $root 'ocr'
    $vision = Join-Path $root 'vision'
    $office = Join-Path $root 'office'
    New-Item -ItemType Directory -Force $licenses | Out-Null

    $ffUrl = 'https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.7z'
    Get-Asset $ffUrl "$staging/ffmpeg.7z" 'a0c715acca3839bfd203e600a7775b83cfe3ff928a4eceb9ca54f2982365901c'
    Expand-Asset "$staging/ffmpeg.7z" "$staging/ffmpeg"
    Copy-BinaryFolder "$staging/ffmpeg" 'ffmpeg.exe' $ffmpeg
    $ffLicense = Get-ChildItem "$staging/ffmpeg" -Recurse -File -Filter LICENSE | Select-Object -First 1
    if ($ffLicense) { Copy-Item $ffLicense.FullName "$licenses/ffmpeg.txt" }
    else { Get-Asset 'https://raw.githubusercontent.com/FFmpeg/FFmpeg/n8.0.1/COPYING.GPLv3' "$licenses/ffmpeg.txt" }
    $ffReadme = Get-ChildItem "$staging/ffmpeg" -Recurse -File -Filter README.txt | Select-Object -First 1
    if ($ffReadme) { Copy-Item $ffReadme.FullName "$licenses/ffmpeg-build.txt" }

    $voiceUrl = 'https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.3/whisper-bin-x64.zip'
    Get-Asset $voiceUrl "$staging/whisper.zip" 'd824b1e37599f882b396e73f1ee0bfd5d0529f700314c48311dcbd00b803321d'
    Expand-Asset "$staging/whisper.zip" "$staging/whisper"
    Copy-BinaryFolder "$staging/whisper" 'whisper-cli.exe' $whisper
    $voiceModel = 'https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin'
    Get-Asset $voiceModel "$whisper/large-v3-turbo.bin" '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2'
    Get-Asset 'https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.8.3/LICENSE' "$licenses/whisper.txt"

    $ocrUrl = 'https://github.com/tesseract-ocr/tesseract/releases/download/5.5.0/tesseract-ocr-w64-setup-5.5.0.20241111.exe'
    Get-Asset $ocrUrl "$staging/tesseract.exe" 'f3fc4236425b690c8be756f35793f77394ee004be0a6460a440c754d892f68bc'
    Expand-Asset "$staging/tesseract.exe" "$staging/tesseract"
    New-Item -ItemType Directory -Force "$ocr/tessdata" | Out-Null
    Get-ChildItem "$staging/tesseract" -Recurse -File |
        Where-Object { $_.Name -eq 'tesseract.exe' -or $_.Extension -eq '.dll' } |
        Copy-Item -Destination $ocr
    $tessdata = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/65727574dfcd264acbb0c3e07860e4e9e9b22185'
    Get-Asset "$tessdata/eng.traineddata" "$ocr/tessdata/eng.traineddata" '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'
    Get-Asset "$tessdata/spa.traineddata" "$ocr/tessdata/spa.traineddata" '6f2e04d02774a18f01bed44b1111f2cd7f3ba7ac9dc4373cd3f898a40ea6b464'
    Get-Asset 'https://raw.githubusercontent.com/tesseract-ocr/tesseract/5.5.0/LICENSE' "$licenses/tesseract.txt"

    $visionUrl = 'https://github.com/ggml-org/llama.cpp/releases/download/b13171/llama-b13171-bin-win-cpu-x64.zip'
    Get-Asset $visionUrl "$staging/llama.zip" '5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef'
    Expand-Asset "$staging/llama.zip" "$staging/llama"
    Copy-BinaryFolder "$staging/llama" 'llama-mtmd-cli.exe' $vision
    $qwen = 'https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/1cd86afb9a95c410a6038ab3b40d8b578c892266'
    Get-Asset "$qwen/Qwen3VL-4B-Instruct-Q4_K_M.gguf" "$vision/4b/model.gguf" '66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a'
    Get-Asset "$qwen/mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf" "$vision/4b/mmproj.gguf" '30ba2c7dd3127a4561b6cba9d13d0f711c91bdb38742e2f56d73c8cb596bd06d'
    Get-Asset 'https://raw.githubusercontent.com/ggml-org/llama.cpp/b13171/LICENSE' "$licenses/llama.txt"
    Copy-Item "$licenses/tesseract.txt" "$licenses/qwen-apache-2.0.txt"

    $officeUrl = 'https://downloadarchive.documentfoundation.org/libreoffice/old/25.8.4.2/win/x86_64/LibreOffice_25.8.4.2_Win_x86-64.msi'
    $msi = Join-Path $staging 'office.msi'
    $extracted = Join-Path $staging 'extracted'
    Get-Asset $officeUrl $msi 'b2b23d91bda5ad6e97b38008b082060a55d2a3c7c269b2c0e78daca865133d48'
    Get-Asset 'https://github.com/activescott/lessmsi/releases/download/v2.12.10/lessmsi-v2.12.10.zip' "$staging/lessmsi.zip" 'b4848a10ddd66ef34310d1266b69a4cc96b77aba7c35297c490a34ea52b17016'
    Expand-Asset "$staging/lessmsi.zip" "$staging/lessmsi"
    $lessmsi = Get-ChildItem "$staging/lessmsi" -Recurse -File -Filter 'lessmsi.exe' | Select-Object -First 1
    if (-not $lessmsi) { throw 'El paquete de extracción no contiene lessmsi.exe.' }
    Write-Host 'Extrayendo los archivos de LibreOffice'
    & $lessmsi.FullName x $msi "$extracted\"
    if ($LASTEXITCODE -ne 0) { throw "No se pudo extraer LibreOffice ($LASTEXITCODE)." }
    $soffice = Get-ChildItem "$staging/extracted" -Recurse -File -Filter 'soffice.exe' |
        Select-Object -First 1
    if (-not $soffice) { throw 'El MSI extraído no contiene soffice.exe.' }
    New-Item -ItemType Directory -Force $office | Out-Null
    Copy-Item -Path (Join-Path $soffice.Directory.Parent.FullName '*') -Destination $office -Recurse
    Get-Asset 'https://raw.githubusercontent.com/LibreOffice/core/libreoffice-25.8.4.2/COPYING' "$licenses/libreoffice.txt"

    # Visual C++ app-local libraries used by the fixed upstream executables.
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw 'El equipo de compilación necesita el redistribuible de Visual C++ para x64.' }
    $redist = Get-ChildItem (Join-Path $vs 'VC/Redist/MSVC') -Directory |
        Where-Object { Test-Path "$($_.FullName)/x64/Microsoft.VC143.CRT" } |
        Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
    if (-not $redist) { throw 'Faltan las bibliotecas redistribuibles de Visual C++ x64.' }
    $crt = Join-Path $redist.FullName 'x64/Microsoft.VC143.CRT'
    $openmp = Join-Path $redist.FullName 'x64/Microsoft.VC143.OpenMP/vcomp140.dll'
    foreach ($engine in @($whisper, $vision, "$office/program")) {
        Copy-Item -Path "$crt/*.dll" -Destination $engine
    }
    Copy-Item $openmp -Destination $whisper
    @'
Microsoft Visual C++ Redistributable x64.
Redistributable Code for Microsoft Visual Studio 2022.
https://learn.microsoft.com/visualstudio/releases/2022/redistribution
https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files
'@ | Set-Content -Encoding utf8 "$licenses/visual-cpp.txt"
    @'
Las fuentes se incluyen en la distribución oficial de LibreOffice. Consulta
office/share/fonts y los avisos incluidos en LibreOffice. Sus fuentes
libres se distribuyen con las licencias SIL OFL, Apache 2.0 o
las indicadas en la documentación de cada familia.
'@ | Set-Content -Encoding utf8 "$licenses/fonts.txt"

    @{
        ffmpeg = @{ version = '8.0.1 Gyan Essentials'; source = 'https://ffmpeg.org/releases/ffmpeg-8.0.1.tar.xz'; distribution = $ffUrl; license = 'GPL-3.0-or-later'; notice = 'ffmpeg.txt' }
        whisper = @{ version = 'whisper.cpp 1.8.3 + large-v3-turbo Q5_0'; source = 'https://github.com/ggml-org/whisper.cpp/tree/v1.8.3'; model = $voiceModel; license = 'MIT'; notice = 'whisper.txt' }
        ocr = @{ version = '5.5.0.20241111 + tessdata_fast 4.1.0'; source = 'https://github.com/tesseract-ocr/tesseract/tree/5.5.0'; distribution = $ocrUrl; license = 'Apache-2.0'; notice = 'tesseract.txt' }
        vision = @{ version = 'llama.cpp b13171 + Qwen3-VL 4B Q4_K_M, proyector Q8_0'; source = 'https://github.com/ggml-org/llama.cpp/tree/b13171'; model = $qwen; license = 'MIT / Apache-2.0'; notice = 'llama.txt' }
        office = @{ version = '25.8.4.2 x64'; source = 'https://downloadarchive.documentfoundation.org/libreoffice/old/25.8.4.2/src/'; distribution = $officeUrl; license = 'MPL-2.0 / LGPL-3.0-or-later y dependencias'; notice = 'libreoffice.txt' }
        runtime = @{ version = $redist.Name; source = 'https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist'; license = 'Microsoft Visual Studio 2022 Redistributable Code'; notice = 'visual-cpp.txt' }
        fonts = @{ version = 'Las incluidas en LibreOffice 25.8.4.2'; source = 'https://downloadarchive.documentfoundation.org/libreoffice/old/25.8.4.2/src/'; license = 'Según familia'; notice = 'fonts.txt' }
    } | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 "$licenses/components.json"
} finally {
    Remove-Item -LiteralPath $staging -Recurse -Force
}
