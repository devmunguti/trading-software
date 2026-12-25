param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("start", "stop", "status")]
    [string]$Action
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $projectRoot "backend"
$frontendDir = Join-Path $projectRoot "frontend"
$runDir = Join-Path $projectRoot ".dev-run"
$backendPidFile = Join-Path $runDir "backend.pid"
$frontendPidFile = Join-Path $runDir "frontend.pid"
$backendOut = Join-Path $runDir "backend.stdout.log"
$backendErr = Join-Path $runDir "backend.stderr.log"
$frontendOut = Join-Path $runDir "frontend.stdout.log"
$frontendErr = Join-Path $runDir "frontend.stderr.log"
$python = Join-Path $backendDir ".venv\Scripts\python.exe"
$vite = Join-Path $frontendDir "node_modules\vite\bin\vite.js"
$nodeCommand = Get-Command "node.exe" -ErrorAction SilentlyContinue

function Get-ManagedProcess {
    param(
        [ValidateSet("backend", "frontend")]
        [string]$Service
    )

    $pidFile = if ($Service -eq "backend") { $backendPidFile } else { $frontendPidFile }
    if (-not (Test-Path -LiteralPath $pidFile)) {
        return $null
    }

    $processId = 0
    $pidText = (Get-Content -LiteralPath $pidFile -Raw).Trim()
    if (-not [int]::TryParse($pidText, [ref]$processId)) {
        Write-Warning "Ignoring invalid $Service PID file."
        Remove-Item -LiteralPath $pidFile -Force
        return $null
    }

    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        Remove-Item -LiteralPath $pidFile -Force
        return $null
    }

    $commandLine = [string]$process.CommandLine
    if ($Service -eq "backend") {
        $expectedExecutable = [IO.Path]::GetFullPath($python)
        $expectedCommand = "-m uvicorn app.main:app"
    }
    else {
        $expectedExecutable = if ($nodeCommand) { [IO.Path]::GetFullPath($nodeCommand.Source) } else { "" }
        $expectedCommand = [IO.Path]::GetFullPath($vite)
    }

    $sameExecutable = $expectedExecutable -and
        [string]::Equals([string]$process.ExecutablePath, $expectedExecutable, [StringComparison]::OrdinalIgnoreCase)
    $sameCommand = $commandLine.IndexOf($expectedCommand, [StringComparison]::OrdinalIgnoreCase) -ge 0
    if (-not ($sameExecutable -and $sameCommand)) {
        Write-Warning "$Service PID $processId no longer matches this app; refusing to stop it."
        Remove-Item -LiteralPath $pidFile -Force
        return $null
    }

    return $process
}

function Test-ListeningPort {
    param([int]$Port)

    $connections = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    return ($connections.Count -gt 0)
}

function Start-ManagedProcess {
    param(
        [ValidateSet("backend", "frontend")]
        [string]$Service,
        [string]$Executable,
        [string]$Arguments,
        [string]$WorkingDirectory,
        [string]$PidFile,
        [string]$StdoutFile,
        [string]$StderrFile
    )

    $existing = Get-ManagedProcess -Service $Service
    if ($existing) {
        Write-Host "$Service is already running (PID $($existing.ProcessId))."
        return
    }

    $port = if ($Service -eq "backend") { 8000 } else { 5173 }
    if (Test-ListeningPort -Port $port) {
        throw "$Service port $port is already occupied by a process not started by this launcher. Stop that service first."
    }

    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments `
        -WorkingDirectory $WorkingDirectory -RedirectStandardOutput $StdoutFile `
        -RedirectStandardError $StderrFile -WindowStyle Hidden -PassThru
    Set-Content -LiteralPath $PidFile -Value $process.Id -NoNewline
    Write-Host "Started $Service (PID $($process.Id))."
}

function Wait-ForEndpoint {
    param(
        [ValidateSet("backend", "frontend")]
        [string]$Service,
        [string]$Url
    )

    $lastError = ""
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (-not (Get-ManagedProcess -Service $Service)) {
            $errorFile = if ($Service -eq "backend") { $backendErr } else { $frontendErr }
            if (Test-Path -LiteralPath $errorFile) {
                Get-Content -LiteralPath $errorFile -Tail 30 | Write-Host
            }
            throw "$Service stopped before becoming ready. Check $errorFile."
        }

        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) {
                Write-Host "$Service is ready at $Url."
                return
            }
        }
        catch {
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Seconds 1
    }

    throw "$Service did not respond at $Url within 30 seconds. $lastError"
}

function Stop-ManagedProcess {
    param(
        [ValidateSet("backend", "frontend")]
        [string]$Service
    )

    $pidFile = if ($Service -eq "backend") { $backendPidFile } else { $frontendPidFile }
    $process = Get-ManagedProcess -Service $Service
    if (-not $process) {
        $port = if ($Service -eq "backend") { 8000 } else { 5173 }
        if (Test-ListeningPort -Port $port) {
            Write-Host "$Service has an unmanaged listener on port $port; it was not stopped."
        }
        else {
            Write-Host "$Service is not running under this launcher."
        }
        return
    }

    Stop-Process -Id $process.ProcessId
    Remove-Item -LiteralPath $pidFile -Force
    Write-Host "Stopped $Service (PID $($process.ProcessId))."
}

if ($Action -eq "start") {
    if (-not (Test-Path -LiteralPath $python)) {
        throw "Backend virtual environment not found. Create backend\.venv and install backend\requirements.txt first."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $backendDir ".env"))) {
        throw "Backend configuration not found. Copy backend\.env.example to backend\.env and configure it first."
    }
    if (-not $nodeCommand) {
        throw "node.exe is not on PATH; install Node.js before starting the frontend."
    }
    if (-not (Test-Path -LiteralPath $vite)) {
        throw "Vite is not installed. Run npm ci from the frontend folder first."
    }

    New-Item -ItemType Directory -Path $runDir -Force | Out-Null
    Start-ManagedProcess -Service "backend" -Executable $python `
        -Arguments "-m uvicorn app.main:app --host 127.0.0.1 --port 8000" `
        -WorkingDirectory $backendDir -PidFile $backendPidFile `
        -StdoutFile $backendOut -StderrFile $backendErr
    Wait-ForEndpoint -Service "backend" -Url "http://127.0.0.1:8000/health"

    $viteArguments = ('"{0}" --host 127.0.0.1' -f $vite)
    Start-ManagedProcess -Service "frontend" -Executable $nodeCommand.Source `
        -Arguments $viteArguments -WorkingDirectory $frontendDir `
        -PidFile $frontendPidFile -StdoutFile $frontendOut -StderrFile $frontendErr
    Wait-ForEndpoint -Service "frontend" -Url "http://127.0.0.1:5173/"

    Write-Host "Open http://localhost:5173. Logs are in .dev-run\."
}
elseif ($Action -eq "stop") {
    Stop-ManagedProcess -Service "frontend"
    Stop-ManagedProcess -Service "backend"
}
else {
    foreach ($service in @("backend", "frontend")) {
        $port = if ($service -eq "backend") { 8000 } else { 5173 }
        $process = Get-ManagedProcess -Service $service
        if ($process) {
            Write-Host "$service running (PID $($process.ProcessId))."
        }
        elseif (Test-ListeningPort -Port $port) {
            Write-Host "$service has an unmanaged listener on port $port."
        }
        else {
            Write-Host "$service stopped."
        }
    }
}
