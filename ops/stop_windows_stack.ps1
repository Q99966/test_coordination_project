param()

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$OpsDir = Join-Path $RepoRoot "runtime\ops"

function Stop-StackProcess {
    param(
        [string]$Name,
        [string]$PidFile
    )

    if (-not (Test-Path $PidFile)) {
        Write-Host "$Name is not running"
        return
    }

    $Pid = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($Pid) {
        $Process = Get-Process -Id $Pid -ErrorAction SilentlyContinue
        if ($Process) {
            Stop-Process -Id $Pid -Force
            Write-Host "Stopped $Name (pid $Pid)"
        } else {
            Write-Host "$Name pid file existed but process $Pid was not running"
        }
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

Stop-StackProcess -Name "structured worker" -PidFile (Join-Path $OpsDir "windows_structured.pid")
Stop-StackProcess -Name "agentic worker" -PidFile (Join-Path $OpsDir "windows_agentic.pid")

Write-Host "Windows stack stopped."
