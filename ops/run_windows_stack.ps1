param(
    [string]$PythonExe = "python",
    [string]$ProjectName = "voice-assistant",
    [string]$Workspace = "",
    [int]$StructuredPollSeconds = 15,
    [int]$AgenticPollSeconds = 15,
    [int]$HealthCheckDelaySeconds = 2,
    [switch]$RunHealthCheck,
    [switch]$AllowDirectToolEdits
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
# Launchers live under ops/, but runtime/, Python entrypoints, and generated/
# remain rooted at the repository parent directory.
$RepoRoot = Split-Path -Parent $ScriptDir
Set-Location $RepoRoot

if ([string]::IsNullOrWhiteSpace($Workspace)) {
    $Workspace = $RepoRoot
}

$OpsDir = Join-Path $RepoRoot "runtime\ops"
New-Item -ItemType Directory -Force -Path $OpsDir | Out-Null

function Start-StackProcess {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$PidFile
    )

    if (Test-Path $PidFile) {
        $ExistingPid = Get-Content $PidFile -ErrorAction SilentlyContinue
        if ($ExistingPid) {
            $Existing = Get-Process -Id $ExistingPid -ErrorAction SilentlyContinue
            if ($Existing) {
                Write-Host "$Name already running with pid $ExistingPid"
                return
            }
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }

    $Process = Start-Process -FilePath $FilePath -ArgumentList $ArgumentList -PassThru -WindowStyle Normal
    Set-Content -Path $PidFile -Value $Process.Id
    Write-Host "Started $Name with pid $($Process.Id)"
}

$StructuredPidFile = Join-Path $OpsDir "windows_structured.pid"
$AgenticPidFile = Join-Path $OpsDir "windows_agentic.pid"

$StructuredArgs = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", (Join-Path $ScriptDir "start_gemini_worker.ps1"),
    "-PythonExe", $PythonExe,
    "-ProjectName", $ProjectName,
    "-Workspace", $Workspace,
    "-PollSeconds", "$StructuredPollSeconds"
)

$AgenticArgs = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", (Join-Path $ScriptDir "start_gemini_agentic_worker.ps1"),
    "-PythonExe", $PythonExe,
    "-ProjectName", $ProjectName,
    "-Workspace", $Workspace,
    "-PollSeconds", "$AgenticPollSeconds"
)

if ($AllowDirectToolEdits) {
    $AgenticArgs += @("-AllowDirectToolEdits")
}

Start-StackProcess -Name "structured worker" -FilePath "powershell.exe" -ArgumentList $StructuredArgs -PidFile $StructuredPidFile
Start-StackProcess -Name "agentic worker" -FilePath "powershell.exe" -ArgumentList $AgenticArgs -PidFile $AgenticPidFile

Write-Host "Windows stack started."

if ($RunHealthCheck) {
    Start-Sleep -Seconds $HealthCheckDelaySeconds
    Write-Host "Running Windows health check..."
    & $PythonExe (Join-Path $RepoRoot "check_stack_health.py") --project-name $ProjectName --scope windows --require-processes
}
else {
    Write-Host "Tip: run health check with:"
    Write-Host "  python .\\check_stack_health.py --project-name $ProjectName --scope windows --require-processes"
}
