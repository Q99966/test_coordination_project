from __future__ import annotations

import re
from datetime import datetime

from db import update_document_with_lock

from .constants import API_CONTRACT_DOCUMENT_ID, PRIMARY_PROJECT_NAME
from .task_intents import is_notes_app_task
from .project_blueprints import is_voice_assistant_task

# Shared API-contract helpers live outside supervisor/worker so both sides can
# evolve the same contract without importing each other.

def extract_contract_block(content: str, block_name: str) -> str:
    pattern = rf"<!-- BEGIN:{block_name} -->(.*?)<!-- END:{block_name} -->"
    match = re.search(pattern, content, flags=re.DOTALL)
    if not match:
        return ""
    return match.group(1).strip()


def has_contract_content(block_content: str) -> bool:
    stripped = block_content.strip()
    return bool(stripped) and not stripped.startswith("_Pending ")


def render_api_contract_document(backend_block: str, frontend_block: str) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    backend_ready = has_contract_content(backend_block)
    frontend_ready = has_contract_content(frontend_block)

    backend_body = backend_block or "_Pending backend draft._"
    frontend_body = frontend_block or "_Pending frontend review._"

    lines = [
        "# Shared API Contract",
        "",
        f"Updated at: {now}",
        "",
        "## Goal",
        "",
        "Coordinate backend and frontend around the same task polling and task update APIs.",
        "",
        "## Backend Draft",
        "",
        "<!-- BEGIN:backend -->",
        backend_body,
        "<!-- END:backend -->",
        "",
        "## Frontend Review",
        "",
        "<!-- BEGIN:frontend -->",
        frontend_body,
        "<!-- END:frontend -->",
        "",
        "## Alignment Status",
        "",
        f"- Backend section: {'ready' if backend_ready else 'pending'}",
        f"- Frontend section: {'ready' if frontend_ready else 'pending'}",
        f"- Supervisor can seed implementation tasks: {'yes' if backend_ready and frontend_ready else 'no'}",
    ]
    return "\n".join(lines)


def build_backend_contract_block(task: dict) -> str:
    task_id = task["task_id"]
    title = task["title"]
    description = task.get("description") or ""
    if is_voice_assistant_task(task):
        return "\n".join(
            [
                "Updated by: codex-backend",
                f"Source task: {task_id} | {title}",
                "",
                "### Scope",
                f"- {description}",
                "- Backend owns session lifecycle, user message submission, and transcript retrieval for the voice assistant prototype.",
                "",
                "### Proposed Endpoints",
                "- `GET /health` returns service readiness metadata.",
                "- `POST /api/sessions` creates a new conversation session and returns `session_id`.",
                "- `GET /api/sessions/{session_id}/messages` returns transcript history in order.",
                "- `POST /api/sessions/{session_id}/messages` accepts `{text}` and returns both the stored user message and the generated assistant reply.",
                "",
                "### Response / Payload Notes",
                "- A message should include `id`, `role`, `text`, and `created_at`.",
                "- Session creation should return `session_id` plus the initial empty message list.",
                "- The first prototype may use deterministic echo/mock assistant replies so the frontend can run end-to-end.",
            ]
        )
    if is_notes_app_task(task):
        return "\n".join(
            [
                "Updated by: codex-backend",
                f"Source task: {task_id} | {title}",
                "",
                "### Scope",
                f"- {description}",
                "- Backend owns the notes list and create-note endpoints for the prototype.",
                "",
                "### Proposed Endpoints",
                "- `GET /api/notes` returns the current notes in reverse chronological order.",
                "- `POST /api/notes` creates a note from `{title, content}` and returns the stored note.",
                "",
                "### Response / Payload Notes",
                "- Each note should include `id`, `title`, `content`, and `created_at`.",
                "- Empty `title` or `content` should be rejected with a clear validation error.",
                "- In-memory storage is acceptable for this controlled prototype task.",
            ]
        )
    return "\n".join(
        [
            "Updated by: codex-backend",
            f"Source task: {task_id} | {title}",
            "",
            "### Scope",
            f"- {description}",
            "- Backend owns task polling and task update endpoints.",
            "",
            "### Proposed Endpoints",
            "- `GET /api/agents/{agent_id}/tasks?status=todo&limit=10`",
            "- `POST /api/tasks/{task_id}/updates`",
            "",
            "### Response / Payload Notes",
            "- Task polling returns `task_id`, `title`, `description`, `priority`, `task_type`, and `related_document_id`.",
            "- Task update payload includes `status`, `summary`, `source_agent_id`, and optional `related_document_id`.",
            "- Task update success response should return the stored `message_id` for traceability.",
        ]
    )


def build_frontend_contract_block(task: dict) -> str:
    task_id = task["task_id"]
    title = task["title"]
    description = task.get("description") or ""
    if is_voice_assistant_task(task):
        return "\n".join(
            [
                "Updated by: gemini-frontend",
                f"Source task: {task_id} | {title}",
                "",
                "### Client Expectations",
                f"- {description}",
                "- Frontend needs to start a session, submit user text, and render the transcript without page reloads.",
                "",
                "### Required Fields",
                "- `POST /api/sessions` should return `session_id` and `messages`.",
                "- `GET /api/sessions/{session_id}/messages` should return an ordered `messages` array.",
                "- `POST /api/sessions/{session_id}/messages` should accept `{text}` and return `{user_message, assistant_message, messages}`.",
                "- Every message item should include `id`, `role`, `text`, and `created_at`.",
                "",
                "### Review Notes",
                "- Validation errors should return a human-readable `message` field so the UI can surface them directly.",
                "- The prototype can use text-only messages; audio streaming can stay out of scope for the first slice.",
            ]
        )
    if is_notes_app_task(task):
        return "\n".join(
            [
                "Updated by: gemini-frontend",
                f"Source task: {task_id} | {title}",
                "",
                "### Client Expectations",
                f"- {description}",
                "- Frontend needs a stable note shape so the list and form flows can stay simple.",
                "",
                "### Required Fields",
                "- `GET /api/notes` should return an array of notes with `id`, `title`, `content`, and `created_at`.",
                "- `POST /api/notes` should accept `{title, content}` and return the created note using the same shape.",
                "- Validation errors should include a human-readable `message` field for UI feedback.",
                "",
                "### Review Notes",
                "- Extra note fields are acceptable, but the required fields above should remain stable.",
                "- The initial UI only depends on list and create flows; delete/update can stay out of scope.",
            ]
        )
    return "\n".join(
        [
            "Updated by: gemini-frontend",
            f"Source task: {task_id} | {title}",
            "",
            "### Client Expectations",
            f"- {description}",
            "- Frontend needs stable task ordering and idempotent task identifiers.",
            "",
            "### Required Fields",
            "- Polling responses should always include `task_id`, `title`, `description`, `priority`, `task_type`, and `related_document_id`.",
            "- Task update responses should expose an acknowledgement handle such as `message_id`.",
            "",
            "### Review Notes",
            "- Frontend should tolerate unknown fields for forward compatibility.",
            "- `related_document_id=api-contract` should allow the UI or worker shell to surface the shared contract directly.",
        ]
    )


def update_shared_api_contract(agent_id: str, task: dict) -> str:
    def build_content(current_document: dict | None) -> str:
        existing_content = current_document["content"] if current_document else ""
        backend_block = extract_contract_block(existing_content, "backend")
        frontend_block = extract_contract_block(existing_content, "frontend")

        if agent_id == "codex-backend":
            backend_block = build_backend_contract_block(task)
        elif agent_id == "gemini-frontend":
            frontend_block = build_frontend_contract_block(task)

        return render_api_contract_document(backend_block, frontend_block)

    update_document_with_lock(
        document_id=API_CONTRACT_DOCUMENT_ID,
        project_name=task.get("project_name") or PRIMARY_PROJECT_NAME,
        title="Shared API Contract",
        document_type="api_contract",
        storage_type="db",
        source_agent_id=agent_id,
        build_content=build_content,
    )
    return API_CONTRACT_DOCUMENT_ID
