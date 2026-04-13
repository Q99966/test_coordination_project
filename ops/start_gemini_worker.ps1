param(
    [string]$PythonExe = "python",
    [string]$AgentId = "gemini-frontend",
    [string]$ProjectName = "voice-assistant",
    [string]$Workspace = "",
    [string]$CommandTemplate = 'gemini -p "Use the stdin content as the full task context. Return JSON only. Do not use any tools." --output-format text --approval-mode plan',
    [int]$Limit = 5,
    [int]$PollSeconds = 15,
    [string]$MockResponseFile = ""
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
# Worker launchers sit under ops/, while the Python worker entrypoint stays in
# the repository root.
$RepoRoot = Split-Path -Parent $ScriptDir
Set-Location $RepoRoot

if ([string]::IsNullOrWhiteSpace($Workspace)) {
    $Workspace = $RepoRoot
}

$Arguments = @(
    (Join-Path $RepoRoot "gemini_worker.py"),
    "--agent-id", $AgentId,
    "--project-name", $ProjectName,
    "--workspace", $Workspace,
    "--limit", "$Limit",
    "--poll-seconds", "$PollSeconds"
)

if (-not [string]::IsNullOrWhiteSpace($CommandTemplate)) {
    $EncodedTemplate = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($CommandTemplate))
    $Arguments += @("--command-template-b64", $EncodedTemplate)
}

if (-not [string]::IsNullOrWhiteSpace($MockResponseFile)) {
    $Arguments += @("--mock-response-file", $MockResponseFile)
}

Write-Host "Starting Gemini worker"
Write-Host "  Agent: $AgentId"
Write-Host "  Project: $ProjectName"
Write-Host "  Workspace: $Workspace"
Write-Host "  PollSeconds: $PollSeconds"
Write-Host "  CommandTemplate: $CommandTemplate"
Write-Host "  PromptSource: stdin"

& $PythonExe @Arguments
