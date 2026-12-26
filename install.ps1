# Installs VST on Windows into %USERPROFILE%\video-tr. Safe to run again: finished parts are skipped.
# Usually started by double-clicking install.cmd. Options:
#   -Dir C:\path      another folder
#   -Model <name>     translation model: translategemma:12b or translategemma:27b
#   -AllowCpu         install without an NVIDIA card (very slow, not tested)
#   -Shortcuts <dir>  create the shortcut only there
param(
    [string]$Dir = (Join-Path $env:USERPROFILE 'video-tr'),
    [ValidateSet('', 'translategemma:12b', 'translategemma:27b')][string]$Model = '',
    [switch]$AllowCpu,
    [string]$Shortcuts = ''
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$src = $PSScriptRoot
$python = '3.11.14'

function Say([string]$text) { Write-Host "`n$text" -ForegroundColor Cyan }
function Stop-Install([string]$text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }
function Invoke-Checked([string]$what, [scriptblock]$cmd) {
    & $cmd
    if ($LASTEXITCODE -ne 0) { Stop-Install "$what failed (code $LASTEXITCODE). Please run this again: finished parts are kept." }
}
# Download and refuse anything that is not exactly the expected file
function Get-Checked([string]$url, [string]$sha256, [string]$file) {
    Invoke-Checked "Download of $url" { curl.exe -fL --retry 3 --progress-bar -o $file $url }
    if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $sha256) { Stop-Install "Checksum does not match: $url" }
}
function Expand-Zip([string]$zip, [string]$to) {
    New-Item -ItemType Directory -Force $to | Out-Null
    Invoke-Checked "Unpacking $zip" { & "$env:SystemRoot\System32\tar.exe" -xf $zip -C $to }
}

Say '1/6  Checking this PC'
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { Stop-Install 'VST needs 64-bit Windows on an Intel or AMD processor.' }
if ([Environment]::OSVersion.Version.Build -lt 19041) { Stop-Install 'VST needs Windows 10 (version 2004) or newer.' }
$ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
if ($ram -lt 15) { Write-Host "Warning: only $ram GB memory. 16 GB or more is recommended." -ForegroundColor Yellow }
$cards = @()
try { $cards = @(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits | Where-Object { $_ -match ', *\d+$' }) } catch { }
$vram = 0
foreach ($c in $cards) { $vram += [int]($c -split ', *')[-1]; Write-Host "Graphics card: $c MB" }
if (-not $cards -and -not $AllowCpu) {
    Stop-Install 'No NVIDIA graphics card with a working driver was found. VST needs one with 8 GB or more.'
}
if ($cards -and $vram -lt 7500) { Write-Host 'Warning: less than 8 GB graphics memory. VST may fail or be slow.' -ForegroundColor Yellow }
# The large model translates a little better but needs about 20 GB of graphics memory
if (-not $Model) { $Model = if ($vram -ge 23000) { 'translategemma:27b' } else { 'translategemma:12b' } }
Write-Host "Translation model: $Model"

New-Item -ItemType Directory -Force $Dir | Out-Null
$Dir = (Resolve-Path $Dir).ProviderPath.TrimEnd('\')
if ($src.TrimEnd('\') -eq $Dir) { Stop-Install "Please keep the downloaded source outside of $Dir." }
$busy = Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith("$Dir\", [StringComparison]::OrdinalIgnoreCase) }
if ($busy) { Stop-Install 'VST is still running. Please close it first.' }
$models = Join-Path $Dir 'models'
$need = if ($Model -like '*27b') { 45 } else { 35 }
$free = [math]::Floor((New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Dir))).AvailableFreeSpace / 1GB)
if (-not (Test-Path "$models\.complete") -and $free -lt $need) { Stop-Install "Not enough free space: $need GB needed, $free GB free." }

$tools = Join-Path $Dir 'tools'
$tmp = Join-Path $Dir '.download'
New-Item -ItemType Directory -Force $tools, $models, "$Dir\projekte", $tmp | Out-Null

Say "2/6  Copying the program to $Dir"
foreach ($d in 'app', 'windows') {
    if (Test-Path "$Dir\$d") { Remove-Item "$Dir\$d" -Recurse -Force }
    Copy-Item "$src\$d" "$Dir\$d" -Recurse
}
Copy-Item "$src\test.mp4", "$src\MANUAL.txt" $Dir -Force

Say '3/6  Tools (uv, ffmpeg, Ollama; about 1.9 GB)'
if (-not (Test-Path "$tools\uv.exe")) {
    Get-Checked 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' `
        '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f' "$tmp\uv.zip"
    Expand-Zip "$tmp\uv.zip" "$tmp\uv"
    Copy-Item (Get-ChildItem "$tmp\uv" -Recurse -Filter uv.exe | Select-Object -First 1).FullName "$tools\uv.exe"
}
if (-not (Test-Path "$tools\ffmpeg\ffmpeg.exe") -or -not (Test-Path "$tools\ffmpeg\ffprobe.exe")) {
    Get-Checked 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip' `
        'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd' "$tmp\ffmpeg.zip"
    Expand-Zip "$tmp\ffmpeg.zip" "$tmp\ffmpeg"
    New-Item -ItemType Directory -Force "$tools\ffmpeg" | Out-Null
    Get-ChildItem "$tmp\ffmpeg" -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination "$tools\ffmpeg" -Force
}
if (-not (Test-Path "$tools\ollama\.complete")) {
    Get-Checked 'https://github.com/ollama/ollama/releases/download/v0.40.26/ollama-windows-amd64.zip' `
        '29af00634c3e9122d0c48bc4973b96b5a1fd62ce359b0a25043c36c522bfc891' "$tmp\ollama.zip"
    Expand-Zip "$tmp\ollama.zip" "$tools\ollama"
    New-Item -ItemType File -Force "$tools\ollama\.complete" | Out-Null
}
Remove-Item $tmp -Recurse -Force

Say '4/6  Python packages (about 4 GB)'
$uv = "$tools\uv.exe"
$env:UV_PYTHON_INSTALL_DIR = "$Dir\python"
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_CACHE_DIR = "$Dir\.uv-cache"
Invoke-Checked 'Installing Python' { & $uv python install --no-bin --no-registry $python }
foreach ($e in 'app', 'tts') {
    if (-not (Test-Path "$Dir\env-$e\Scripts\python.exe")) {
        Invoke-Checked 'Creating the Python environment' { & $uv venv --python $python "$Dir\env-$e" }
    }
    # The lock files are complete, so no package may bring its own versions. Every version is fixed,
    # so it is safe to look in both places: PyTorch's own index (CUDA builds) and PyPI (the rest)
    Invoke-Checked 'Installing the Python packages' {
        & $uv pip install --python "$Dir\env-$e\Scripts\python.exe" --no-deps --index-strategy unsafe-best-match `
            --extra-index-url https://download.pytorch.org/whl/cu128 -r "$Dir\windows\$e.lock"
    }
}
if (Test-Path "$Dir\.uv-cache") { Remove-Item "$Dir\.uv-cache" -Recurse -Force }

$gb = if ($Model -like '*27b') { 24 } else { 15 }
Say "5/6  AI models (about $gb GB, this takes a while)"
if (-not (Test-Path "$models\Spracherkennung.bereit")) {
    Invoke-Checked 'Downloading the speech recognition' { & "$Dir\env-app\Scripts\python.exe" -W ignore "$Dir\windows\modelle.py" erkennung }
}
if (-not (Test-Path "$models\Stimme.bereit")) {
    Invoke-Checked 'Downloading the voice' { & "$Dir\env-tts\Scripts\python.exe" -W ignore "$Dir\windows\modelle.py" stimme }
}
$chosen = if (Test-Path "$models\uebersetzung.txt") { (Get-Content "$models\uebersetzung.txt" -Raw).Trim() } else { '' }
if ($chosen -ne $Model) {
    $env:OLLAMA_HOST = '127.0.0.1:11999'
    $env:OLLAMA_MODELS = "$models\ollama"
    $server = Start-Process "$tools\ollama\ollama.exe" 'serve' -WindowStyle Hidden -PassThru
    try {
        foreach ($i in 1..60) {
            curl.exe -fs -o NUL "http://$env:OLLAMA_HOST/api/version"
            if ($LASTEXITCODE -eq 0) { break }
            Start-Sleep -Milliseconds 500
        }
        & "$tools\ollama\ollama.exe" pull $Model
        $pulled = $LASTEXITCODE -eq 0
    } finally {
        taskkill.exe /T /F /PID $server.Id | Out-Null
    }
    if (-not $pulled) { Stop-Install 'The translation model could not be downloaded. Please run this again.' }
    [IO.File]::WriteAllText("$models\uebersetzung.txt", $Model)
}
New-Item -ItemType File -Force "$models\.complete" | Out-Null

Say '6/6  Creating the shortcuts'
$places = if ($Shortcuts) { $Shortcuts } else { [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop') }
$shell = New-Object -ComObject WScript.Shell
foreach ($place in $places) {
    $link = $shell.CreateShortcut((Join-Path $place 'VST.lnk'))
    $link.TargetPath = "$Dir\env-app\Scripts\pythonw.exe"
    $link.Arguments = "`"$Dir\windows\start.pyw`""
    $link.WorkingDirectory = $Dir
    $link.IconLocation = "$Dir\windows\App.ico"
    $link.Description = 'VST - Video Speech Translator'
    $link.Save()
}

Say 'Done. Open VST from the desktop or the Start menu.'
Write-Host "Check everything with a short test video:  & `"$Dir\env-app\Scripts\python.exe`" `"$Dir\app\selbsttest.py`""
exit 0
