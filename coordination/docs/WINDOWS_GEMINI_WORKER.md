# Windows Gemini Worker

This document shows how WSL Codex and a Windows Gemini CLI process collaborate without directly controlling each other.

## Topology

```text
WSL
  supervisor.py
  worker.py (codex-backend)
  shared repo mount
        |
        |  same PostgreSQL protocol
        v
PostgreSQL
  tasks
  agent_messages
  documents
        ^
        |
        |  same PostgreSQL protocol
Windows
  gemini_worker.py
  Gemini CLI
  same repo or synced workspace
```

## Collaboration Model

- `supervisor.py` creates and sequences tasks for project `voice-assistant`.
- `worker.py` in WSL consumes backend tasks as `codex-backend`.
- `gemini_worker.py` on Windows consumes structured frontend tasks as `gemini-frontend`.
- Both workers write back:
  - `task_update` messages into `agent_messages`
  - shared documents into `documents`
  - code artifacts into the shared repo workspace
- The supervisor never needs to scrape the Gemini terminal. It only reads the shared database and generated files.

## Why This Is Stable

- WSL and Windows are loosely coupled. Either side can restart independently.
- Resume is natural because state is already in PostgreSQL.
- Auditability is preserved because prompts, stdout, stderr, documents, and task updates are all persisted.
- This supports future expansion to multiple Windows or WSL workers without changing the protocol.

## Frontend Task Modes

The Windows Gemini worker is now explicitly a structured worker.

Structured frontend tasks:

- API contract review and shared document updates
- Implementation tasks that can be completed from provided context
- Handoff, review, summary, and generated artifact tasks

Agentic frontend tasks:

- Multi-file repo exploration
- Open-ended UI refactors
- Tasks that require independent tool use to discover the solution

If a task is marked or inferred as `frontend_agentic`, `gemini_worker.py` will refuse it and report a blocker instead of pretending it can safely complete the task. The current schema still stores legacy task types, so this route is encoded in the task description rather than the `tasks.task_type` column.

The runtime demo exposes this explicitly through `POST /api/demo/seed-agentic-task`, which creates a frontend task intended to be rejected by the structured worker.

There is now also a minimal [gemini_agentic_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_agentic_worker.py) skeleton for future open-ended frontend tasks. It filters for the `frontend_agentic` route marker and now supports the same structured artifact write-back pattern as the structured worker:

- optional shared document update
- optional workspace file write
- `task_update` message back to supervisor

For the primary `voice-assistant` project, [supervisor.py](/home/chen/workspace/test_coordination_project/coordination/supervisor.py) now recognizes the specific blocker emitted by the structured worker and can auto-create an agentic follow-up task instead of leaving the reroute entirely manual.
When such a follow-up exists, the agentic worker prefers the follow-up task and skips re-consuming the original source task.

## Workspace Options

### Option A: Shared repo path

- Put the repo on Windows, for example `C:\coordination`.
- Access it from WSL via `/mnt/c/coordination`.
- Run `gemini_worker.py` on Windows against `C:\coordination`.
- Run `supervisor.py` and WSL workers against `/mnt/c/coordination`.

This is the easiest way to get both sides writing the same files.

Recommended write-scope rules for the shared workspace:

- Structured worker:
  - may update shared documents
  - should write generated artifacts under `generated/`
- Agentic worker:
  - defaults to inspect-only / proposal-only execution
  - should emit documents plus proposal artifacts under `generated/agentic/`
  - should not overwrite repo files in place unless direct edits are explicitly enabled
  - should not create arbitrary new root-level files
- Core shared documents such as `api-contract` should be treated as protected by default for the agentic lane. The adapter will redirect those writes into `frontend-agentic-handoff`.

### Option B: Patch exchange

- Let WSL and Windows keep separate worktrees.
- Have Gemini produce patch or artifact files only.
- Let the supervisor or a merger worker apply them later.

This is safer for conflicts, but more complex. For the current prototype, use Option A first.

## Windows Worker Flow

`gemini_worker.py` does this:

1. Poll tasks assigned to `gemini-frontend` in project `voice-assistant`.
2. Reject tasks that require agentic frontend execution.
3. Build a prompt using:
   - task fields
   - startup resume
   - related document content
4. Invoke Gemini CLI through a command template. The adapter always sends the full prompt on stdin, so the CLI does not need a `--prompt-file` feature.
5. Parse a structured response from Gemini CLI.
6. Optionally:
   - update a shared document in `documents`
   - write a code artifact into the repo
7. Mark the task `done` or `blocked`.
8. Insert a `task_update` message for the supervisor.

For safety, code artifacts from the default agentic lane are now redirected into `generated/agentic/` proposal storage instead of overwriting repo files in place. Direct in-place edits are reserved for explicit `-AllowDirectToolEdits` runs.

When you review and accept one of those proposal artifacts, apply it intentionally with [promote_agentic_proposal.py](/home/chen/workspace/test_coordination_project/coordination/promote_agentic_proposal.py) rather than copying files by hand.

## Expected Response Format

The adapter now asks Gemini CLI to emit JSON only and to avoid tool use:

```json
{
  "title": "Task completed: Frontend contract follow-up",
  "status": "done",
  "summary": "Updated frontend handoff notes and emitted a runtime artifact.",
  "related_document_id": "frontend-handoff-note",
  "document": {
    "document_id": "frontend-handoff-note",
    "document_type": "design",
    "document_title": "Frontend Handoff Note",
    "document_content": "# Frontend Handoff Note\n\n- Confirmed the frontend expects `message_id` in task update responses."
  },
  "code_artifact": {
    "code_path": "generated/windows_gemini_note.txt",
    "code_content": "Windows Gemini worker produced this artifact through the adapter skeleton."
  }
}
```

The adapter still accepts the older line-based format as a fallback, but JSON is now the primary contract.

## Example Startup

### WSL side

```bash
python supervisor.py
python worker.py codex-backend
```

### Windows side

PowerShell example:

```powershell
.\start_gemini_worker.ps1 `
  -AgentId gemini-frontend `
  -ProjectName voice-assistant `
  -Workspace C:\coordination `
  -CommandTemplate 'gemini -p "Use the stdin content as the full task context. Return JSON only. Do not use any tools." --output-format text --approval-mode plan' `
  -PollSeconds 15
```

Agentic worker example:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -AgentId gemini-frontend `
  -ProjectName runtime-demo `
  -Workspace C:\coordination
```

By default this launcher now runs the agentic lane in inspect-only mode:

- Gemini may inspect files and reason across the repo
- final document and code writes are expected to come back through JSON for the adapter to apply
- adapter-written code artifacts are redirected into `generated/agentic/` proposal paths instead of overwriting existing repo files
- direct workspace edits via Gemini tools are disabled unless you pass `-AllowDirectToolEdits`

If you intentionally want the agentic lane to edit files directly through Gemini CLI tools:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -AgentId gemini-frontend `
  -ProjectName runtime-demo `
  -Workspace C:\coordination `
  -AllowDirectToolEdits
```

If you want to test the adapter without Gemini CLI:

```powershell
.\start_gemini_worker.ps1 `
  -ProjectName runtime-demo `
  -Workspace C:\coordination `
  -MockResponseFile .\samples\sample_gemini_response.txt `
  -PollSeconds 0
```

If you prefer to invoke Python directly, the equivalent command is:

```powershell
python .\gemini_worker.py `
  --agent-id gemini-frontend `
  --project-name voice-assistant `
  --workspace C:\coordination `
  --command-template 'gemini -p "Use the stdin content as the full task context. Return JSON only. Do not use any tools." --output-format text --approval-mode plan' `
  --poll-seconds 15
```

The command template can still reference `{prompt_file}` if you want a shell pipeline, but that is no longer required. The default path is:

```text
Python adapter -> stdin -> gemini CLI
```

## Runtime Files

The Windows adapter writes execution artifacts under:

```text
runtime/gemini_worker/<task_id>/
  prompt.txt
  stdout.txt
  stderr.txt
```

This makes failures debuggable without depending on terminal scrollback.

## Recommended Windows Setup

1. Put the repo on a Windows path such as `C:\coordination`.
2. Make sure `python`, `gemini`, and PostgreSQL credentials are available in the same PowerShell session.
3. Launch `.\start_gemini_worker.ps1`.
4. Let WSL run `supervisor.py` and the Codex backend worker against the same database.

At that point the collaboration pattern is:

- WSL supervisor seeds frontend tasks.
- Windows Gemini worker polls them every `PollSeconds`.
- Gemini CLI writes back structured results through the adapter.
- WSL supervisor consumes those `task_update` messages and continues scheduling.

## Recommended Next Step

Once the adapter is running on Windows, the next worthwhile improvement is to define one or two concrete frontend task classes with fixed response contracts, so the Gemini side does not need to infer everything from free-form prompts.
