# Install a crane release on Windows: the wheel (sha256 checked) as a uv tool, the release player, the install record.
# No clone, no Unity. The ROS side (crane sim up with a stack) needs Docker Desktop; the player alone does not.
#
#   $env:CRANE_VERSION='X.Y.Z'; irm https://github.com/1unarzDev/crane_sim/releases/download/vX.Y.Z/install.ps1 | iex
#
# CRANE_VERSION picks the release (default: the latest); CRANE_RELEASES overrides where releases live.
# Everything is in one function called on the last line, so a download cut short runs nothing.

function Install-Crane {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    $releases = if ($env:CRANE_RELEASES) { $env:CRANE_RELEASES.TrimEnd('/') } else { 'https://github.com/1unarzDev/crane_sim/releases' }
    $version = if ($env:CRANE_VERSION) { $env:CRANE_VERSION.TrimStart('v') } else { '' }
    $url = if ($version) { "$releases/download/v$version" } else { "$releases/latest/download" }
    $bin = Join-Path $HOME '.local\bin'

    Write-Host "install: the release wheel from $url, uv tool crane in $bin, the player, the install record"

    # uv: on PATH, in ~/.local/bin, else its installer
    $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
    if (-not $uv -and (Test-Path (Join-Path $bin 'uv.exe'))) { $uv = Join-Path $bin 'uv.exe' }
    if (-not $uv) {
        Write-Host '+ installing uv (astral.sh)'
        $env:UV_INSTALL_DIR = $bin; $env:UV_NO_MODIFY_PATH = '1'
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
        $uv = Join-Path $bin 'uv.exe'
    }

    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("crane-install-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $release = Invoke-RestMethod "$url/release.json"
        if (-not $release.wheel.name) { throw "the release at $url has no wheel" }
        $wheel = Join-Path $tmp $release.wheel.name
        Write-Host "+ download $($release.wheel.name)"
        Invoke-WebRequest "$url/$($release.wheel.name)" -OutFile $wheel
        $got = (Get-FileHash $wheel -Algorithm SHA256).Hash.ToLower()
        if ($got -ne $release.wheel.sha256) { throw "$($release.wheel.name) has sha256 $got, the release says $($release.wheel.sha256)" }

        $env:UV_TOOL_BIN_DIR = $bin
        & $uv tool install --quiet --force --python 3.12 $wheel
        if ($LASTEXITCODE) { throw "uv tool install failed ($LASTEXITCODE)" }
        $crane = Join-Path $bin 'crane.exe'
        & $crane --version

        $update = @('update', '--player-only')
        if ($version) { $update += @('--version', $version) }
        & $crane @update
        if ($LASTEXITCODE) { throw "crane update --player-only failed ($LASTEXITCODE)" }

        $py = Join-Path (& $uv tool dir) 'crane\Scripts\python.exe'
        & $py -m crane.install record --kind release --components core,player
    } finally {
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    }

    # The player renders through Vulkan: its loader comes with every current GPU driver.
    if (-not (Test-Path (Join-Path $env:SystemRoot 'System32\vulkan-1.dll'))) {
        Write-Warning 'no Vulkan (vulkan-1.dll): the sim cannot render. Install the current graphics driver from Intel, AMD or NVIDIA (not the Windows Update one), then run crane doctor'
    }

    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (($userPath -split ';') -notcontains $bin) {
        [Environment]::SetEnvironmentVariable('Path', "$bin;$userPath", 'User')
        Write-Host "install: added $bin to your PATH (open a new terminal)"
    }
    Write-Host 'install: done. Next: crane doctor, then crane sim up --display window'
}

Install-Crane
