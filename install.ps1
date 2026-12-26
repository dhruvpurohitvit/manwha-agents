# Bear installer for Windows 10/11:  irm https://raw.githubusercontent.com/dhruvpurohitvit/manwha-agents/main/install.ps1 | iex
$ErrorActionPreference = 'Stop'
$home_ = Join-Path $env:LOCALAPPDATA 'Bear'
$src = if ($env:BEAR_SOURCE) { $env:BEAR_SOURCE } else { 'https://github.com/dhruvpurohitvit/manwha-agents/archive/refs/heads/main.zip' }
function Refresh { $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + $env:Path }
function Need($cmd, $id) {
  if (Get-Command $cmd -ErrorAction SilentlyContinue) { return }
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "Please install $id first, then run this again." }
  Write-Host "Installing $id"
  winget install --id $id -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
  Refresh
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { throw "$id was installed. Open a new PowerShell window and run this again." }
}
function Run($what, [scriptblock]$do) { Write-Host $what; & $do; if ($LASTEXITCODE) { throw "$what failed" } }
Need node 'OpenJS.NodeJS.LTS'; Need ffmpeg 'Gyan.FFmpeg'; Need uv 'astral-sh.uv'
New-Item -ItemType Directory -Force $home_ | Out-Null
$app = Join-Path $home_ 'app'
$zip = Join-Path $env:TEMP 'bear.zip'; $tmp = Join-Path $env:TEMP ('bear-' + [guid]::NewGuid())
if (Test-Path $src) { Copy-Item $src $zip -Force } else { Invoke-WebRequest $src -OutFile $zip -UseBasicParsing }
Expand-Archive $zip $tmp
$root = (Get-ChildItem $tmp -Recurse -Filter requirements.txt | Select-Object -First 1).DirectoryName
New-Item -ItemType Directory -Force $app | Out-Null
Copy-Item "$root\*" $app -Recurse -Force   # keeps projects, voices and models from an earlier install
Set-Location $app
if (-not (Test-Path .venv)) { Run 'Preparing Python' { uv venv -q --python 3.12 .venv } }
Run 'Installing Python parts' { uv pip install -q --python .venv\Scripts\python.exe -r requirements.txt }
Run 'Installing the drawing engine' { npm ci --prefix renderer --silent --no-audit --no-fund }
"@echo off`r`nset PYTHONUTF8=1`r`ncd /d `"$app`"`r`n.venv\Scripts\python.exe -m swarm %*" | Set-Content -Encoding ascii (Join-Path $home_ 'bear.cmd')
$user = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($user -split ';') -notcontains $home_) { [Environment]::SetEnvironmentVariable('Path', "$user;$home_", 'User') }
$env:Path += ";$home_"
if (-not $env:BEAR_NO_MODELS) { Run 'Downloading the free models once (about 2 GB, or 7.5 GB with a graphics card)' { & "$home_\bear.cmd" setup --clone } }
Write-Host "`nReady. Type:  bear"
