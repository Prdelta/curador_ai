$ErrorActionPreference = 'Stop'

$projectDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $projectDir '.venv\Scripts\python.exe'
$logDir = Join-Path $projectDir 'data\logs'
$apiUrl = 'http://127.0.0.1:8700/health'
$panelUrl = 'http://127.0.0.1:8501/health'
$ownedProcesses = [System.Collections.Generic.List[System.Diagnostics.Process]]::new()
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

function Get-SettingValue([string]$Name, [string]$Fallback) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if (-not [string]::IsNullOrWhiteSpace($value)) { return $value.Trim().Trim('"').Trim("'") }

    $envFile = Join-Path $projectDir '.env'
    if (Test-Path -LiteralPath $envFile) {
        foreach ($line in Get-Content -LiteralPath $envFile) {
            $match = [regex]::Match($line, "^\s*$([regex]::Escape($Name))\s*=\s*(.*?)\s*$")
            if ($match.Success) { return $match.Groups[1].Value.Trim().Trim('"').Trim("'") }
        }
    }
    return $Fallback
}

$ollamaBaseUrl = (Get-SettingValue 'OLLAMA_BASE_URL' 'http://127.0.0.1:11434').TrimEnd('/')
$ollamaUrl = "$ollamaBaseUrl/api/tags"
$model = Get-SettingValue 'OLLAMA_MODEL' 'qwen3.5:4b'

function Test-Endpoint([string]$Url) {
    try { $null = Invoke-RestMethod -Uri $Url -TimeoutSec 3; return $true }
    catch { return $false }
}

function Wait-Endpoint([string]$Url, [System.Diagnostics.Process]$Process, [int]$TimeoutSeconds, [string]$Label) {
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Test-Endpoint $Url) { Write-Host "  Listo: $Label"; return }
        if ($Process.HasExited) { throw "$Label se cerró durante el arranque. Revisa los logs en $logDir" }
        Start-Sleep -Seconds 2
    }
    throw "Tiempo agotado esperando $Label. Revisa los logs en $logDir"
}

function Start-TrackedProcess([string]$FilePath, [string[]]$Arguments, [string]$Name, [string]$WorkingDirectory) {
    $process = Start-Process -FilePath $FilePath -ArgumentList $Arguments -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir "$Name.stdout.log") `
        -RedirectStandardError (Join-Path $logDir "$Name.stderr.log")
    $ownedProcesses.Add($process)
    return $process
}

function Stop-ProjectService([int]$Port) {
    $listeners = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    foreach ($listener in $listeners) {
        $processId = $listener.OwningProcess
        $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
        # The Windows venv launcher can spawn the base Python executable as
        # the listener. In that case ExecutablePath is outside .venv, while
        # CommandLine still includes this project's venv Python path.
        $isProjectPython = $processInfo -and (
            ($processInfo.ExecutablePath -and
                ([System.IO.Path]::GetFullPath($processInfo.ExecutablePath) -eq [System.IO.Path]::GetFullPath($python))) -or
            ($processInfo.CommandLine -and $processInfo.CommandLine.Contains($python))
        )
        if ($isProjectPython -and $processInfo.CommandLine -and
            ($processInfo.CommandLine.Contains('dashboard\app.py') -or $processInfo.CommandLine.Contains('-m app.main'))) {
            Write-Host "  Reiniciando servicio anterior de este proyecto en puerto $Port..."
            Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
        }
    }
}

function Find-OllamaExecutable {
    $command = Get-Command ollama -ErrorAction SilentlyContinue
    if ($command -and $command.Source) { return $command.Source }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'),
        (Join-Path $env:LOCALAPPDATA 'Ollama\ollama.exe'),
        (Join-Path $env:ProgramFiles 'Ollama\ollama.exe')
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) { return $candidate }
    }
    return $null
}

try {
    if (-not (Test-Path -LiteralPath $python)) { throw "No existe el entorno virtual: $python. Instala las dependencias primero." }
    Write-Host 'Iniciando CuradorAI con Ollama, API FastAPI y panel Flask.'

    # Recargar código Python: no reutilizar instancias que puedan tener rutas viejas.
    Stop-ProjectService 8501
    Stop-ProjectService 8700
    Start-Sleep -Milliseconds 500

    if (-not (Test-Endpoint $ollamaUrl)) {
        $ollamaExe = Find-OllamaExecutable
        if (-not $ollamaExe) { throw 'No encuentro Ollama. Instálalo o agrega ollama.exe al PATH.' }
        Write-Host "  Iniciando servicio Ollama: $ollamaExe"
        $ollamaProcess = Start-TrackedProcess -FilePath $ollamaExe -Arguments @('serve') -Name 'ollama' -WorkingDirectory $projectDir
        Wait-Endpoint $ollamaUrl $ollamaProcess 45 'Ollama'
    } else { Write-Host '  Ollama: activo.' }

    $tags = Invoke-RestMethod -Uri $ollamaUrl -TimeoutSec 5
    $modelNames = @($tags.models | ForEach-Object { $_.name })
    if ($modelNames -notcontains $model) { throw "Falta el modelo configurado '$model'. Descárgalo con: ollama pull $model" }
    Write-Host "  Modelo ${model}: disponible."

    if (-not (Test-Endpoint $apiUrl)) {
        Write-Host '  Iniciando API FastAPI...'
        $api = Start-TrackedProcess -FilePath $python -Arguments @('-m', 'app.main') -Name 'curador-api' -WorkingDirectory $projectDir
        Wait-Endpoint $apiUrl $api 60 'API FastAPI'
    } else { Write-Host '  API FastAPI: ya estaba activa.' }

    if (-not (Test-Endpoint $panelUrl)) {
        Write-Host '  Iniciando panel Flask...'
        $panel = Start-TrackedProcess -FilePath $python -Arguments @('dashboard\app.py') -Name 'curador-dashboard' -WorkingDirectory $projectDir
        Wait-Endpoint $panelUrl $panel 60 'Panel Flask'
    } else { Write-Host '  Panel Flask: ya estaba activo.' }

    Start-Process 'http://127.0.0.1:8501'
    Write-Host 'CuradorAI está listo. Cierra esta ventana para detener los servicios iniciados.'
    if ($panel) { $panel.WaitForExit() } else { while (Test-Endpoint $panelUrl) { Start-Sleep -Seconds 3 } }
} catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    foreach ($process in $ownedProcesses) {
        try { if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue } }
        catch { }
    }
}
