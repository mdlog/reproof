# Sets up and starts a Reproof miner on Windows 11 (22H2 or later), through WSL 2.
#
# In PowerShell opened with "Run as administrator":
#
#   irm https://raw.githubusercontent.com/mdlog/reproof/main/scripts/windows/install-miner.ps1 | iex
#
# Safe to run again; each run continues where the last one stopped. What it does:
#   1. installs WSL 2 with Ubuntu if missing (Windows may ask for a restart, Ubuntu asks for a user name);
#   2. turns on WSL mirrored networking, so the miner inside WSL is reachable on this PC's addresses;
#   3. opens the miner's TCP port in the Hyper-V and Windows firewalls;
#   4. installs Docker Desktop with winget if missing (you accept its terms and start it once);
#   5. runs scripts/install-miner.sh inside Ubuntu, which installs Reproof and starts the miner.
#
# Optional settings, set before running ($env:REPROOF_LAN = '1', for example):
#   REPROOF_DISTRO        WSL distribution (Ubuntu)
#   REPROOF_PORT          miner port (8091)
#   REPROOF_LAN=1         publish this PC's LAN address: only for a validator on the same network
#                         running with --allow-private-endpoints. No router setup needed.
#   REPROOF_EXTERNAL_IP, REPROOF_WALLET, REPROOF_HOTKEY, REPROOF_POLICY, REPROOF_NO_START: passed on
#                         to install-miner.sh (see that script).

function Install-ReproofMiner {
    # No global 'Stop': Windows PowerShell 5.1 would turn any stderr line of wsl.exe into a fatal error.
    $distro = if ($env:REPROOF_DISTRO) { $env:REPROOF_DISTRO } else { 'Ubuntu' }
    $port = if ($env:REPROOF_PORT) { [int]$env:REPROOF_PORT } else { 8091 }
    $installer = 'https://raw.githubusercontent.com/mdlog/reproof/main/scripts/install-miner.sh'
    $wslVm = '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}'     # the Hyper-V firewall's id for WSL
    function Say($text) { Write-Host "==> $text" -ForegroundColor Green }

    $principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Warning 'Open PowerShell with "Run as administrator" and run the command again.'; return
    }
    $build = [int](Get-CimInstance Win32_OperatingSystem).BuildNumber
    if ($build -lt 22621) {
        Write-Warning "Windows build $build. Mirrored WSL networking needs Windows 11 22H2 (build 22621) or later; see docs/MINING.md for the port-proxy route."
        return
    }

    # 1. WSL 2 and the distribution
    $env:WSL_UTF8 = '1'
    $have = @(& wsl.exe --list --quiet 2>$null) -replace "`0", '' | ForEach-Object { $_.Trim() } | Where-Object { $_ }
    if ($have -notcontains $distro) {
        Say "installing WSL 2 with $distro"
        & wsl.exe --install -d $distro
        Write-Host ''
        Write-Host "When $distro has finished setting up (restart Windows if it asked, then create the Linux user name and password), run this command again."
        return
    }

    # 2. Mirrored networking, in %UserProfile%\.wslconfig; other settings in the file are kept
    $config = Join-Path $env:USERPROFILE '.wslconfig'
    $lines = [System.Collections.Generic.List[string]]::new()
    if (Test-Path $config) { foreach ($l in @(Get-Content $config)) { $lines.Add([string]$l) } }
    $mode = -1; $section = -1
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match '^\s*networkingMode\s*=') { $mode = $i }
        if ($lines[$i] -match '^\s*\[wsl2\]\s*$') { $section = $i }
    }
    if ($mode -lt 0 -or $lines[$mode] -notmatch '=\s*mirrored\s*$') {
        Say "turning on mirrored networking in $config"
        if ($mode -ge 0) { $lines[$mode] = 'networkingMode=mirrored' }
        elseif ($section -ge 0) { $lines.Insert($section + 1, 'networkingMode=mirrored') }
        else { $lines.Add('[wsl2]'); $lines.Add('networkingMode=mirrored') }
        Set-Content -Path $config -Value $lines -Encoding ascii -ErrorAction Stop
        & wsl.exe --shutdown
    }

    # 3. Firewalls: only the miner's port, only inbound TCP
    if (-not (Get-NetFirewallHyperVRule -Name 'ReproofMiner' -ErrorAction SilentlyContinue)) {
        Say "opening TCP port $port for WSL (Hyper-V firewall)"
        New-NetFirewallHyperVRule -Name 'ReproofMiner' -DisplayName "Reproof miner (TCP $port)" -Direction Inbound `
            -VMCreatorId $wslVm -Protocol TCP -LocalPorts $port -ErrorAction Stop | Out-Null
    }
    if (-not (Get-NetFirewallRule -Name 'ReproofMiner' -ErrorAction SilentlyContinue)) {
        Say "opening TCP port $port (Windows firewall)"
        New-NetFirewallRule -Name 'ReproofMiner' -DisplayName "Reproof miner (TCP $port)" -Direction Inbound `
            -Protocol TCP -LocalPort $port -Action Allow -ErrorAction Stop | Out-Null
    }

    # 4. Docker Desktop
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Warning 'Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this again.'; return
        }
        Say 'installing Docker Desktop'
        & winget install -e --id Docker.DockerDesktop
        Write-Host ''
        Write-Host "Start Docker Desktop once, accept its terms, check Settings > Resources > WSL integration is on for $distro, then run this command again."
        return
    }
    & wsl.exe -d $distro --exec docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Docker is not reachable inside $distro. Start Docker Desktop and turn on Settings > Resources > WSL integration for $distro, then run this again."
        return
    }

    # 5. Reproof itself, inside WSL
    $vars = @("REPROOF_PORT=$port")
    foreach ($name in 'REPROOF_LAN', 'REPROOF_EXTERNAL_IP', 'REPROOF_WALLET', 'REPROOF_HOTKEY', 'REPROOF_POLICY', 'REPROOF_NO_START', 'REPROOF_DIR') {
        $value = [Environment]::GetEnvironmentVariable($name)
        if ($value) {
            if ($value -notmatch '^[A-Za-z0-9._/~:-]+$') { Write-Warning "$name has characters this script does not pass on: $value"; return }
            $vars += "$name=$value"
        }
    }
    Say "running the Reproof installer inside $distro"
    & wsl.exe -d $distro --cd '~' --exec bash -c "$($vars -join ' ') bash <(curl -fsSL $installer)"
}
Install-ReproofMiner
