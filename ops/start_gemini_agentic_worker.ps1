param(
    [string]$PythonExe = "python",
    [string]$AgentId = "gemini-frontend",
    [string]$ProjectName = "voice-assistant",
    [string]$Workspace = "",
    [string]$CommandTemplate = '',
    [int]$Limit = 5,
    [string]$MockResponseFile = "",
    [int]$PollSeconds = 0,
    [switch]$AllowDirectToolEdits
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

if ([string]::IsNullOrWhiteSpace($CommandTemplate)) {
    if ($AllowDirectToolEdits) {
        $CommandTemplate = 'gemini -p "Use the stdin content as the full agentic task context. You may use tools when needed. Return JSON only at the end." --output-format text --approval-mode auto_edit'
    } else {
        $CommandTemplate = 'gemini -p "Use the stdin content as the full agentic task context. You may inspect files when needed, but do not modify workspace files directly. Return JSON only at the end." --output-format text --approval-mode plan'
    }
}

$EncodedTemplate = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($CommandTemplate))

$Arguments = @(
    (Join-Path $RepoRoot "gemini_agentic_worker.py"),
    "--agent-id", $AgentId,
    "--project-name", $ProjectName,
    "--workspace", $Workspace,
    "--limit", "$Limit",
    "--poll-seconds", "$PollSeconds",
    "--command-template-b64", $EncodedTemplate
)

if ($AllowDirectToolEdits) {
    $Arguments += @("--allow-direct-tool-edits")
}

if (-not [string]::IsNullOrWhiteSpace($MockResponseFile)) {
    $Arguments += @("--mock-response-file", $MockResponseFile)
}

Write-Host "Starting Gemini agentic worker"
Write-Host "  Agent: $AgentId"
Write-Host "  Project: $ProjectName"
Write-Host "  Workspace: $Workspace"
Write-Host "  PollSeconds: $PollSeconds"
Write-Host "  CommandTemplate: $CommandTemplate"
Write-Host "  PromptSource: stdin"
Write-Host "  AllowDirectToolEdits: $AllowDirectToolEdits"

& $PythonExe @Arguments
