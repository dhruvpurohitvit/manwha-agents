# Bear for Windows 10 and 11, no administrator needed:
#   irm https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.ps1 | iex
# Everything goes into %LOCALAPPDATA%\Bear. Run it again to update; your stories, voices and models stay.
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$ffmpeg = 'https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.zip'
$ffmpegSha = 'E2AAEAA0FDBC397D4794828086424D4AAA2102CEF1FB6874F6FFD29C0B88B673'
$source = if ($env:BEAR_SOURCE) { $env:BEAR_SOURCE } else { 'https://github.com/dhruvpurohitvit/manwha-agents/archive/refs/heads/main.zip' }
$bear = Join-Path $env:LOCALAPPDATA 'Bear'; $app = Join-Path $bear 'app'; $bin = Join-Path $bear 'ffmpeg\bin'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('bear-' + [guid]::NewGuid())
New-Item -ItemType Directory -Force $app, $tmp | Out-Null
function Has($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Run($what, [scriptblock]$do) { Write-Host $what; & $do; if ($LASTEXITCODE) { throw "$what did not work" } }
function Get-File($url, $to) {
  for ($i = 1; ; $i++) { try { Invoke-WebRequest $url -OutFile $to -UseBasicParsing; return } catch { if ($i -ge 4) { throw }; Start-Sleep (5 * $i) } }
}
try {
  if (-not (Has uv)) {
    Write-Host 'Getting uv, which looks after Python'
    Get-File 'https://astral.sh/uv/install.ps1' "$tmp\uv.ps1"
    powershell -NoProfile -ExecutionPolicy Bypass -File "$tmp\uv.ps1" | Out-Null
    $env:Path = "$HOME\.local\bin;$env:Path"
    if (-not (Has uv)) { throw 'uv was not installed. Install it from https://docs.astral.sh/uv and run this again.' }
  }
  if (-not (Test-Path "$bin\ffmpeg.exe") -and -not ((Has ffmpeg) -and (Has ffprobe))) {
    Write-Host 'Getting FFmpeg, which makes the video (about 100 MB)'
    Get-File $ffmpeg "$tmp\ffmpeg.zip"
    if ((Get-FileHash "$tmp\ffmpeg.zip" -Algorithm SHA256).Hash -ne $ffmpegSha) { throw 'The FFmpeg download was damaged. Run this again.' }
    Expand-Archive "$tmp\ffmpeg.zip" "$tmp\ffmpeg"
    New-Item -ItemType Directory -Force $bin | Out-Null
    Get-ChildItem "$tmp\ffmpeg" -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination $bin -Force
  }
  Write-Host 'Getting Bear'
  if (Test-Path $source) { Copy-Item $source "$tmp\bear.zip" } else { Get-File $source "$tmp\bear.zip" }
  Expand-Archive "$tmp\bear.zip" "$tmp\bear"
  $new = (Get-ChildItem "$tmp\bear" -Recurse -Filter pyproject.toml | Select-Object -First 1).DirectoryName
  Copy-Item "$new\*" $app -Recurse -Force
} finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
Run 'Preparing Python and its parts' { uv sync -q --project $app --locked --no-dev --no-install-project --python 3.12 }

Set-Content -Encoding ascii (Join-Path $bear 'bear.cmd') "@call `"%~dp0app\bear.bat`" %*"
$user = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($user -split ';') -notcontains $bear) { [Environment]::SetEnvironmentVariable('Path', ("$user;$bear").TrimStart(';'), 'User') }
$env:Path += ";$bear"
$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Bear.lnk'))
$link.TargetPath = Join-Path $bear 'bear.cmd'; $link.WorkingDirectory = $bear; $link.Save()

$card = (Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object Name -match 'NVIDIA' | Select-Object -First 1).Name
if ($card -and -not (Has nvidia-smi)) { Write-Warning "Found $card, but its driver is missing. Install it from https://www.nvidia.com/drivers, then run this again, or Bear will paint very slowly." }
if ($env:BEAR_NO_MODELS) { Run 'Looking at this computer' { & "$bear\bear.cmd" setup --check } }
else { Run 'Looking at this computer, then downloading what it needs (about 8 GB, once; a stopped download carries on)' { & "$bear\bear.cmd" setup --clone --listen } }
Write-Host "`nReady. Next time, open Bear from the Start menu or type:  bear"
if (-not $env:BEAR_NO_OPEN) { & "$bear\bear.cmd" }
