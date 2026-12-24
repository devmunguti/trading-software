$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms

$root = Split-Path -Parent $PSCommandPath
$backend = Join-Path $root "backend"
$pidFile = Join-Path $backend ".snr-server.pid"
$stdoutLog = Join-Path $backend "snr-server.out.log"
$stderrLog = Join-Path $backend "snr-server.err.log"
$port = 8000

function Show-Message([string]$message, [System.Windows.Forms.MessageBoxIcon]$icon) {
    [System.Windows.Forms.MessageBox]::Show(
        $message,
        "SNR Storylines",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        $icon
    ) | Out-Null
}

if (Test-Path $pidFile) {
    $serverId = 0
    $parsed = [int]::TryParse((Get-Content $pidFile -Raw).Trim(), [ref]$serverId)
    $server = $null
    if ($parsed) {
        $server = Get-CimInstance Win32_Process -Filter "ProcessId = $serverId" -ErrorAction SilentlyContinue
    }

    if ($server -and $server.CommandLine -match '(?i)-m\s+uvicorn\s+app\.main:app' -and
        $server.CommandLine -match "(?i)--port\s+$port(\s|$)") {
        Stop-Process -Id $serverId
        Wait-Process -Id $serverId -Timeout 10 -ErrorAction SilentlyContinue
        Remove-Item $pidFile -Force
        Show-Message "The local SNR backend has been stopped." ([System.Windows.Forms.MessageBoxIcon]::Information)
        exit 0
    }

    Remove-Item $pidFile -Force
}

$venvPython = Join-Path $backend ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    $python = $venvPython
} else {
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        Show-Message "Python was not found. Install Python or create backend\.venv using backend\requirements.txt." ([System.Windows.Forms.MessageBoxIcon]::Error)
        exit 1
    }
    $python = $pythonCommand.Source
}

$process = Start-Process -FilePath $python `
    -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$port") `
    -WorkingDirectory $backend `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -PassThru

$ready = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    $process.Refresh()
    if ($process.HasExited) {
        break
    }
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 2
        if ($health.ok) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

if (-not $ready) {
    if (-not $process.HasExited) {
        Stop-Process -Id $process.Id
    }
    $details = if (Test-Path $stderrLog) { Get-Content $stderrLog -Tail 12 | Out-String } else { "No server log was created." }
    Show-Message "The local backend did not start. Check backend\snr-server.err.log.`r`n`r`n$details" ([System.Windows.Forms.MessageBoxIcon]::Error)
    exit 1
}

Set-Content -Path $pidFile -Value $process.Id -NoNewline
Start-Process "http://127.0.0.1:$port/docs"
Show-Message "The local SNR backend is running. Double-click Run SNR.bat again to stop it." ([System.Windows.Forms.MessageBoxIcon]::Information)
