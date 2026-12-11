# Host the Nazariya database (local Supabase in Docker) on a Windows PC, for a dev machine in the same network.
# Installs what's missing (WSL 2, Docker Desktop, Supabase CLI; optionally Ollama), starts Supabase, applies the
# migrations + seed, opens the ports to the LAN only, and writes .logs\db-remote.env for the dev machine.
#
# Run from the repo folder (it needs supabase\ and scripts\), in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\db-host.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\db-host.ps1 -Ip 192.168.1.50      # if the IP guess is wrong
#   powershell -ExecutionPolicy Bypass -File scripts\db-host.ps1 -AllowFrom 192.168.1.20   # only the dev Mac may connect
#   powershell -ExecutionPolicy Bypass -File scripts\db-host.ps1 -WithOllama           # also install Ollama for the LAN
#   powershell -ExecutionPolicy Bypass -File scripts\db-host.ps1 -WithOllama -PullModels   # ...and pull qwen3:4b + bge-m3
# It asks for admin rights (UAC) itself. Safe to re-run: finished steps are skipped. If it says to restart Windows
# (first WSL install), restart and run it again.
param(
  [string]$Ip = "",
  # Only these machines may connect (comma-separated IPs, e.g. your Mac's). Default: the whole local subnet.
  [string]$AllowFrom = "",
  [switch]$WithOllama,
  [switch]$PullModels
)

# Native tools write progress to stderr; in Windows PowerShell 5.1 "Stop" would turn that into errors.
# Exit codes are checked explicitly instead.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"

function Step($msg) { Write-Host "`n> $msg" -ForegroundColor Cyan }
function Info($msg) { Write-Host "  $msg" }
function Fail($msg) { Write-Host "`nERROR: $msg" -ForegroundColor Red; Read-Host "Press Enter to close"; exit 1 }
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Refresh-Path {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Add-UserPath($dir) {
  $user = [Environment]::GetEnvironmentVariable("Path", "User")
  if (-not $user) { $user = "" }
  if (($user -split ";") -notcontains $dir) {
    [Environment]::SetEnvironmentVariable("Path", ($user.TrimEnd(";") + ";" + $dir).TrimStart(";"), "User")
  }
  Refresh-Path
}

# ---------------------------------------------------------------- admin rights (UAC)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
  [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  Write-Host "Asking for administrator rights (needed for WSL, Docker Desktop and the firewall)..."
  $argList = @("-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
  if ($Ip) { $argList += @("-Ip", $Ip) }
  if ($AllowFrom) { $argList += @("-AllowFrom", $AllowFrom) }
  if ($WithOllama) { $argList += "-WithOllama" }
  if ($PullModels) { $argList += "-PullModels" }
  Start-Process powershell -Verb RunAs -ArgumentList $argList
  exit 0
}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Test-Path "supabase\config.toml")) { Fail "Run this from the repo folder: supabase\config.toml not found in $Root" }
New-Item -ItemType Directory -Force .logs | Out-Null
Start-Transcript -Append -Path (Join-Path $Root ".logs\db-host.log") | Out-Null

# ---------------------------------------------------------------- winget
Step "Package manager (winget)"
if (-not (Have winget)) {
  Fail "winget is missing. Install 'App Installer' from the Microsoft Store (or update Windows), then re-run."
}
Info "winget $(winget --version)"
function Winget-Install($id, $name) {
  Info "Installing $name..."
  winget install --exact --id $id --silent --accept-source-agreements --accept-package-agreements
  # -1978335189 = already installed / no newer version
  if ($LASTEXITCODE -ne 0 -and $LASTEXITCODE -ne -1978335189) { Fail "Installing $name failed (winget exit $LASTEXITCODE)." }
  Refresh-Path
}

# ---------------------------------------------------------------- WSL 2 (Docker Desktop's engine)
Step "WSL 2"
$needReboot = $false
wsl.exe --status *> $null
if ($LASTEXITCODE -ne 0) {
  Info "Installing WSL 2 (Windows Subsystem for Linux)..."
  wsl.exe --install --no-distribution
  if ($LASTEXITCODE -ne 0) {
    # Older Windows 10 builds: turn the features on directly.
    dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart | Out-Null
    dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart | Out-Null
  }
  $needReboot = $true
} else {
  wsl.exe --update *> $null
  Info "WSL is installed."
}

# ---------------------------------------------------------------- Docker Desktop
Step "Docker Desktop"
$dockerExe = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
if (-not (Test-Path $dockerExe)) {
  Winget-Install "Docker.DockerDesktop" "Docker Desktop"
  # The installer adds this to the machine PATH; make it visible to this session too.
  $env:Path += ";" + (Join-Path $env:ProgramFiles "Docker\Docker\resources\bin")
  $needReboot = $true   # docker-users group membership + WSL need a fresh login
} else {
  Info "Docker Desktop is installed."
}
# Let this user talk to Docker without admin rights.
$me = "$env:USERDOMAIN\$env:USERNAME"
net localgroup docker-users "$me" /add *> $null

if ($needReboot) {
  Write-Host "`nRestart Windows now, then run this script again to finish." -ForegroundColor Yellow
  Write-Host "(WSL / Docker Desktop were just installed; they only work after a restart.)"
  Stop-Transcript | Out-Null
  Read-Host "Press Enter to close"
  exit 0
}

# ---------------------------------------------------------------- start Docker
Step "Starting Docker"
if (-not (Have docker)) { $env:Path += ";" + (Join-Path $env:ProgramFiles "Docker\Docker\resources\bin") }
docker info *> $null
if ($LASTEXITCODE -ne 0) {
  Start-Process $dockerExe
  Write-Host "  Waiting for Docker Desktop to start. On its first start, accept its terms in the Docker window" -ForegroundColor Yellow
  Write-Host "  (you can skip the sign-in / survey). Waiting up to 5 minutes" -NoNewline
  $ok = $false
  for ($i = 0; $i -lt 150; $i++) {
    Start-Sleep -Seconds 2
    docker info *> $null
    if ($LASTEXITCODE -eq 0) { $ok = $true; break }
    if ($i % 5 -eq 0) { Write-Host "." -NoNewline }
  }
  Write-Host ""
  if (-not $ok) { Fail "Docker didn't come up. Open Docker Desktop, finish its first-run screens, wait for 'Engine running', then re-run." }
}
Info "Docker is running ($(docker version --format '{{.Server.Version}}' 2>$null))."
# Start Docker Desktop on login, so the database comes back after a reboot.
$settings = Join-Path $env:APPDATA "Docker\settings-store.json"
if (-not (Test-Path $settings)) { $settings = Join-Path $env:APPDATA "Docker\settings.json" }
if (Test-Path $settings) {
  try {
    $j = Get-Content $settings -Raw | ConvertFrom-Json
    if ($j.PSObject.Properties.Name -contains "AutoStart") { $j.AutoStart = $true }
    else { $j | Add-Member -NotePropertyName AutoStart -NotePropertyValue $true }
    $j | ConvertTo-Json -Depth 20 | Set-Content -Encoding UTF8 $settings
    Info "Docker Desktop will start when you log in."
  } catch { Info "Couldn't set Docker Desktop to start on login; turn it on in Docker Desktop > Settings > General." }
}

# ---------------------------------------------------------------- Supabase CLI
Step "Supabase CLI"
$sbDir = Join-Path $env:LOCALAPPDATA "supabase-cli"
if (-not (Have supabase) -and (Test-Path (Join-Path $sbDir "supabase.exe"))) { Add-UserPath $sbDir }
if (-not (Have supabase)) {
  $arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "amd64" }
  $url = "https://github.com/supabase/cli/releases/latest/download/supabase_windows_$arch.tar.gz"
  Info "Downloading $url"
  New-Item -ItemType Directory -Force $sbDir | Out-Null
  $tgz = Join-Path $env:TEMP "supabase_cli.tar.gz"
  try { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tgz } catch { Fail "Download failed: $($_.Exception.Message)" }
  tar.exe -xzf $tgz -C $sbDir
  Remove-Item $tgz -Force
  if (-not (Test-Path (Join-Path $sbDir "supabase.exe"))) { Fail "supabase.exe not found after extracting the download." }
  Add-UserPath $sbDir
}
Info "Supabase CLI $(supabase --version)"

# ---------------------------------------------------------------- Supabase (the database)
Step "Starting Supabase (first run downloads ~2 GB of images; takes a few minutes)"
supabase status *> $null
if ($LASTEXITCODE -ne 0) {
  supabase start
  if ($LASTEXITCODE -ne 0) { Fail "supabase start failed (see the output above and .logs\db-host.log)." }
} else {
  Info "Supabase is already running."
}
supabase migration up --local
if ($LASTEXITCODE -ne 0) { Fail "Applying migrations failed." }

# ---------------------------------------------------------------- LAN address + firewall
Step "Network"
if (-not $Ip) {
  $Ip = (Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" } |
         Select-Object -First 1).IPv4Address.IPAddress
}
if (-not $Ip) { Fail "Couldn't detect this PC's LAN IP; re-run with it: scripts\db-host.ps1 -Ip 192.168.1.50" }
Info "This PC's LAN address: $Ip"

# The LAN must be a Private network profile for the rule below to apply on Wi-Fi/Ethernet at home.
Get-NetConnectionProfile | Where-Object { $_.NetworkCategory -eq "Public" -and $_.IPv4Connectivity -ne "Disconnected" } |
  ForEach-Object {
    Write-Host "  Network '$($_.Name)' is set to Public; set it to Private if this is your home network" -ForegroundColor Yellow
    Write-Host "  (Settings > Network & internet > your connection > Private network)."
  }
# The local CLI uses well-known defaults (Postgres password 'postgres', public demo API keys), so anyone who can
# reach these ports has full access: allow them on Private networks only, and ideally from the dev machine only.
$remote = if ($AllowFrom) { $AllowFrom -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ } } else { @("LocalSubnet") }
function Set-LanRule($name, $ports) {
  Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  New-NetFirewallRule -DisplayName $name -Direction Inbound -Protocol TCP -LocalPort $ports `
    -RemoteAddress $remote -Profile Private -Action Allow | Out-Null
}
Set-LanRule "Nazariya Supabase (LAN)" @(54321, 54322, 54323, 54324)
Info "Firewall: ports 54321-54324 open on Private networks, from: $($remote -join ', ')"
if (-not $AllowFrom) { Info "Tip: re-run with -AllowFrom <dev machine IP> so only that machine can connect." }

(supabase status -o env) -replace '127\.0\.0\.1', $Ip -replace 'localhost', $Ip | Set-Content -Encoding ascii .logs\db-remote.env

# ---------------------------------------------------------------- Ollama (optional)
if ($WithOllama) {
  Step "Ollama (network)"
  $ollamaApp = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
  if (-not (Have ollama) -and -not (Test-Path $ollamaApp)) { Winget-Install "Ollama.Ollama" "Ollama" }
  # Listen on the network, not only on this PC.
  [Environment]::SetEnvironmentVariable("OLLAMA_HOST", "0.0.0.0", "User")
  $env:OLLAMA_HOST = "0.0.0.0"
  Get-Process -Name "ollama*" -ErrorAction SilentlyContinue | Stop-Process -Force
  Start-Sleep -Seconds 2
  if (Test-Path $ollamaApp) { Start-Process $ollamaApp } else { Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden }
  Set-LanRule "Ollama (LAN)" @(11434)
  Info "Firewall: port 11434 open on Private networks, from: $($remote -join ', ') (Ollama has no password)."
  $up = $false
  for ($i = 0; $i -lt 30; $i++) {
    try { Invoke-RestMethod "http://127.0.0.1:11434/api/version" -TimeoutSec 2 | Out-Null; $up = $true; break } catch { Start-Sleep 1 }
  }
  if (-not $up) { Info "Ollama didn't answer yet; open it from the Start menu." }
  elseif ($PullModels) {
    Refresh-Path
    Info "Pulling qwen3:4b and bge-m3 (a few GB)..."
    ollama pull qwen3:4b
    ollama pull bge-m3
  }
  Info "In the admin > Models & routing > Ollama on other PCs, add this PC with address $Ip"
}

# ---------------------------------------------------------------- done
Stop-Transcript | Out-Null
Write-Host ""
Write-Host "Database host ready at $Ip" -ForegroundColor Green
Write-Host "  Studio:  http://${Ip}:54323     Admin login codes (Mailpit):  http://${Ip}:54324"
Write-Host "  Details for the dev machine: $Root\.logs\db-remote.env"
Write-Host ""
Write-Host "On the dev machine, with that file copied over:"
Write-Host "  bash scripts/use-remote-db.sh $Ip path/to/db-remote.env"
Write-Host ""
Write-Host "After a reboot: Docker Desktop starts on login and Supabase's containers restart with it."
Write-Host "If they don't, run this script again."
