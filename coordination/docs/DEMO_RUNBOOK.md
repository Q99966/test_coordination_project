# Demo Runbook

This runbook is the shortest reliable path to demonstrate the current prototype.

It covers two flows:

1. Main collaboration flow in `voice-assistant`
2. Windows Gemini worker flow in `runtime-demo`

The current Windows worker is a structured frontend worker. It is intended for:

- API contract review
- implementation tasks with enough provided context
- handoff notes and review summaries

It is not intended for open-ended multi-file exploration. Those tasks should be routed to a future agentic frontend worker.

## Prerequisites

- PostgreSQL is running and reachable from both WSL and Windows.
- The database already contains the prototype tables and seed data used by this repo.
- The same repo is visible from:
  - WSL
  - Windows
- Gemini CLI is installed on Windows and `gemini --help` works.

## Database Environment Variables

Both WSL and Windows use the same variables from [config.py](/home/chen/workspace/test_coordination_project/coordination/config.py).

Default values are:

```text
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=ai_collaboration_test
DB_USER=ai_collaboration
DB_PASSWORD=123456
```

If your database is not using the defaults, set these explicitly in both environments.

WSL example:

```bash
export DB_HOST=127.0.0.1
export DB_PORT=5432
export DB_NAME=ai_collaboration_test
export DB_USER=ai_collaboration
export DB_PASSWORD=123456
```

Windows PowerShell example:

```powershell
$env:DB_HOST = "127.0.0.1"
$env:DB_PORT = "5432"
$env:DB_NAME = "ai_collaboration_test"
$env:DB_USER = "ai_collaboration"
$env:DB_PASSWORD = "123456"
```

## One-Time Setup

### WSL

```bash
python -m py_compile config.py db.py worker.py supervisor.py demo_server.py gemini_worker.py
```

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -U pip
pip install -r requirements.txt
gemini --help
```

## Flow A: Main Collaboration Loop

This flow demonstrates the original project-scoped loop for `voice-assistant`.

Run these commands in WSL from the repo root:

```bash
python supervisor.py
python worker.py codex-backend
python supervisor.py
```

Expected result:

- `supervisor.py` processes pending updates first.
- `worker.py codex-backend` consumes backend tasks only for `voice-assistant`.
- `project-sync-summary` refreshes.
- If the shared documents are complete, supervisor may seed follow-up tasks.

Optional inspection:

```bash
python - <<'PY'
from db import fetch_all_tasks
for row in fetch_all_tasks(limit=50, project_name='voice-assistant'):
    print(row)
PY
```

## Flow B: Runtime Demo Server

This flow demonstrates the browser-facing demo backed by PostgreSQL.

Run in WSL:

```bash
python demo_server.py
```

Open:

```text
http://127.0.0.1:8765/demo
```

Expected result:

- The page loads tasks from project `runtime-demo`.
- Submitting `done` or `blocked` updates changes task state in PostgreSQL.
- Demo updates are immediately marked processed so they do not pollute the main supervisor loop.

Optional API checks:

```bash
curl -s 'http://127.0.0.1:8765/api/demo/state'
curl -s 'http://127.0.0.1:8765/api/agents/gemini-frontend/tasks?status=todo&limit=10'
```

## Flow C: Windows Gemini Worker, Mock Mode

This validates the adapter without invoking the real Gemini model.

Run in Windows PowerShell:

```powershell
python -c "from db import update_task_status; update_task_status('task-000015', 'todo', 'reset for mock Gemini worker test')"

.\start_gemini_worker.ps1 `
  -ProjectName runtime-demo `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -MockResponseFile .\samples\sample_gemini_response.txt `
  -PollSeconds 0
```

Expected result:

- The worker finds `task-000015`.
- It writes:
  - `runtime\gemini_worker\task-000015\prompt.txt`
  - `runtime\gemini_worker\task-000015\stdout.txt`
  - `runtime\gemini_worker\task-000015\stderr.txt`
- It updates task state and inserts a `task_update`.

## Flow D: Windows Gemini Worker, Real CLI

This is the main cross-OS demonstration.

Run in Windows PowerShell:

```powershell
python -c "from db import update_task_status; update_task_status('task-000015', 'todo', 'reset for real Gemini worker test')"

.\start_gemini_worker.ps1 `
  -ProjectName runtime-demo `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 0
```

Current default behavior:

- `start_gemini_worker.ps1` sends the full prompt on stdin.
- `gemini_worker.py` invokes Gemini CLI with:

```text
gemini -p "Use the stdin content as the full task context. Return JSON only. Do not use any tools." --output-format text --approval-mode plan
```

Expected result:

- The worker processes `task-000015`.
- `stdout.txt` contains a JSON object.
- `stderr.txt` may contain credential cache notices, but should not show argument errors.
- The task becomes `done` or `blocked` based on the JSON payload.

## Flow E: Structured Worker Rejects Agentic Task

This flow demonstrates that the Windows Gemini worker will not pretend it can safely execute open-ended frontend work.

1. Start the demo server in WSL:

```bash
python demo_server.py
```

2. Open the browser demo and click `Seed Agentic Task`.

3. In Windows PowerShell, run:

```powershell
.\start_gemini_worker.ps1 `
  -ProjectName runtime-demo `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 0
```

Expected result:

- The seeded task appears as a frontend task with `execution_mode=agentic`.
- `gemini_worker.py` refuses it.
- The task is marked `blocked`.
- A `task_update` explains that this Windows worker only handles structured frontend tasks.

## Flow F: Minimal Agentic Worker Skeleton

This flow is a routing demonstration, not a production-ready coding workflow.

After seeding the agentic task, run in Windows PowerShell:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName runtime-demo `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination
```

Expected result:

- The agentic worker picks up only tasks marked with the `frontend_agentic` route.
- It writes runtime artifacts under `runtime\gemini_agentic_worker\<task_id>\`.
- It inserts a `task_update` and can optionally write:
  - a shared document
  - a workspace file artifact

This worker is intentionally minimal. Its purpose right now is to prove that structured and agentic frontend tasks can have separate execution lanes.

By default, the launcher now runs the agentic worker in inspect-only proposal mode. Gemini may inspect files, but final document and code writes should come back through JSON so the adapter can apply its document and path safety rules. In this mode, code artifacts are redirected into `generated/agentic/` instead of overwriting existing repo files. Pass `-AllowDirectToolEdits` only when you explicitly want Gemini CLI to edit workspace files via tools.

If you want to test the skeleton without real model execution:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName runtime-demo `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -MockResponseFile .\samples\sample_gemini_agentic_response.txt
```

The current mock response also demonstrates:

- document write-back to `frontend-agentic-handoff`
- file write-back to `generated/frontend_agentic_note.txt`

Current safety guard:

- if the agentic lane proposes any code artifact while direct edits are disabled, the adapter redirects it into `generated/agentic/` proposal storage instead of overwriting repo files in place
- if it tries to overwrite a protected shared document such as `api-contract`, the adapter redirects that write into `frontend-agentic-handoff`

If you want to manually apply an approved proposal after review, use:

```powershell
python .\promote_agentic_proposal.py .\generated\agentic\proposals\demo_frontend.html --dry-run
python .\promote_agentic_proposal.py .\generated\agentic\proposals\demo_frontend.html
```

By default the script infers the real target path by stripping the `generated/agentic/proposals/` prefix. It only allows creating new files under approved top-level directories such as `generated/`, `frontend/`, and `backend/`.

The supervisor summary now also reports pending proposal artifacts from `generated/agentic/proposals/`. Refresh it from WSL with:

```bash
python supervisor.py
```

Then inspect `project-sync-summary` for the `## Agentic Proposals` section.

## Flow H: Controlled Simple Fullstack Test

This is the recommended larger end-to-end test for the current prototype. It seeds a notes-app contract flow first, then backend implementation, then three agentic frontend proposal tasks constrained to specific target files.

Seed the tasks from WSL:

```bash
python seed_simple_fullstack_test.py
```

Expected task set:

- `Draft notes app backend API contract`
- `Review notes app API contract from frontend perspective`
- `Implement simple notes API backend`
- `Propose notes app HTML file only`
- `Propose notes app CSS file only`
- `Propose notes app JS file only`

Then run the workflow in this order:

WSL:

```bash
python supervisor.py
python worker.py codex-backend
python supervisor.py
```

Windows structured worker:

```powershell
.\start_gemini_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 0
```

Windows agentic worker, default proposal-only mode:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination
```

Refresh summary from WSL:

```bash
python supervisor.py
```

Review generated proposals under `generated/agentic/proposals/`, then promote selected ones:

```powershell
python .\promote_agentic_proposal.py .\generated\agentic\proposals\frontend\index.html --dry-run
python .\promote_agentic_proposal.py .\generated\agentic\proposals\frontend\index.html
```

Success criteria:

- structured lane handles backend contract, frontend contract review, and backend implementation in the right order
- agentic lane produces proposal artifacts instead of overwriting real files by default
- HTML/CSS/JS proposal tasks target `frontend/index.html`, `frontend/styles/app.css`, and `frontend/js/app.js`
- `project-sync-summary` shows frontend lanes and `## Agentic Proposals`
- promoted proposal files land in the intended real repo paths

To rerun this controlled fullstack test without manually resetting tasks, use:

WSL or PowerShell:

```bash
python reset_simple_fullstack_test.py --dry-run
python reset_simple_fullstack_test.py
```

Reset modes:

- default `full`: resets backend + structured tasks to `todo`, keeps agentic source tasks `blocked` only when a follow-up already exists, resets agentic follow-up tasks to `todo`, and clears proposal artifacts
- `--mode agentic`: reruns only the agentic follow-up proposal stage

To check the current state of the controlled fullstack test:

```bash
python check_simple_fullstack_test.py
```

If you have already promoted the expected frontend files and want the checker to require them:

```bash
python check_simple_fullstack_test.py --require-promoted-files
```

## Recovering After Interrupted Runs

If a worker loses network or is interrupted mid-run, the most common failure mode is that a task is left in `doing`.

To preview stale interrupted tasks and their runtime traces:

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --dry-run
```

To recover all stale interrupted tasks older than the default threshold:

```bash
python recover_interrupted_tasks.py --project-name voice-assistant
```

To recover a specific task immediately:

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --task-id task-000026 --dry-run
python recover_interrupted_tasks.py --project-name voice-assistant --task-id task-000026
```

Useful options:

- `--agent-id gemini-frontend`: only recover one worker lane
- `--stale-minutes 30`: require a longer idle window before recovery
- `--reset-status blocked`: mark the interrupted task blocked instead of sending it back to `todo`

## Flow G: Supervisor Auto-Reroute In Main Project

For the primary `voice-assistant` project, supervisor now contains a narrow reroute rule:

- if a pending `task_update` says the structured Windows worker blocked a task because it only handles structured frontend work
- and the source task is marked with the `frontend_agentic` route
- supervisor auto-creates an agentic follow-up task

This keeps the main project closer to a real routed workflow, even though the browser demo still exposes the lanes manually.

To demonstrate the full chain in `voice-assistant`, first seed an agentic source task from WSL:

```bash
python seed_agentic_frontend_task.py
```

Then run:

```bash
python supervisor.py
```

Windows structured worker:

```powershell
.\start_gemini_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 0
```

WSL supervisor again:

```bash
python supervisor.py
```

Windows agentic worker:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -MockResponseFile .\samples\sample_gemini_agentic_response.txt
```

Expected result:

- The structured worker blocks the original task.
- Supervisor auto-creates an agentic follow-up task.
- The agentic worker consumes that follow-up task and skips re-consuming the original source task.
- `project-sync-summary` shows the frontend lane state and reroute counts.

## Verification Commands

### Windows

```powershell
Get-Content .\runtime\gemini_worker\task-000015\stdout.txt
Get-Content .\runtime\gemini_worker\task-000015\stderr.txt
python -c "from db import fetch_recent_task_updates; import pprint; pprint.pp(fetch_recent_task_updates('runtime-demo', limit=5))"
```

### WSL

```bash
python - <<'PY'
from db import fetch_project_tasks, fetch_recent_task_updates, get_document
print("TASKS")
for row in fetch_project_tasks('runtime-demo', limit=20):
    print(row)
print("UPDATES")
for row in fetch_recent_task_updates('runtime-demo', limit=10):
    print(row)
print("DOCUMENT")
print(get_document('frontend-handoff-note'))
PY
```

## What Counts As Success

The Windows Gemini worker demo is successful when all of these are true:

- `start_gemini_worker.ps1` starts without argument errors.
- `task-000015` is picked up and processed.
- `runtime\gemini_worker\task-000015\stdout.txt` contains structured JSON.
- `tasks.status` changes from `todo` to `done` or `blocked`.
- A new `task_update` appears in `agent_messages`.

The cross-OS architecture is validated when these are also true:

- WSL supervisor and backend worker can still run independently.
- Windows Gemini worker can consume frontend tasks through the same PostgreSQL protocol.
- Shared files and shared documents remain visible to both sides.

## Common Failures

### `Unknown arguments: prompt-file`

Cause:

- Windows is still using an old command template that assumes `gemini --prompt-file`.

Fix:

- Use the updated [start_gemini_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_worker.ps1).
- Confirm the printed command template includes `-p` and `--approval-mode plan`.

### `FileNotFoundError: [WinError 2]`

Cause:

- Python cannot directly create the Gemini process even though PowerShell can.

Fix:

- Use the current [gemini_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_worker.py), which falls back to shell execution automatically.

### Gemini emits prose before JSON

Cause:

- The model ignored the JSON-only instruction.

Fix:

- Keep the current worker version. It is JSON-first and can still recover by extracting the most plausible top-level JSON object.

## Demo Narrative

If you need to explain the prototype live, use this sequence:

1. Show that `supervisor.py` and `worker.py codex-backend` already collaborate through PostgreSQL.
2. Show that `demo_server.py` exposes the same task state through a browser.
3. Show that Windows Gemini worker picks up a frontend task from `runtime-demo`.
4. Show `stdout.txt` containing the structured Gemini result.
5. Show the updated task state and recent `task_update` rows.
6. Explain that the supervisor does not scrape terminal output. It consumes the structured write-back produced by the worker.
