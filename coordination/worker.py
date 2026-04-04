from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import sys
import uuid

from db import (
    fetch_todo_tasks,
    get_agent_by_agent_id,
    get_document,
    get_startup_resume,
    insert_reply_message,
    mark_task_blocked,
    mark_task_doing,
    mark_task_done,
    update_document_with_lock,
)
from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    BACKEND_IMPLEMENTATION_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
    detect_route,
)

API_CONTRACT_DOCUMENT_ID = "api-contract"
BACKEND_IMPLEMENTATION_DOCUMENT_ID = "backend-implementation-plan"
FRONTEND_IMPLEMENTATION_DOCUMENT_ID = "frontend-implementation-plan"
PRIMARY_PROJECT_NAME = "voice-assistant"
GENERATED_DIR = Path(__file__).resolve().parent / "generated"
BACKEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "backend_api.py"
NOTES_BACKEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "notes_backend.py"
FRONTEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "frontend_client.ts"


def generate_message_id() -> str:
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:6]
    return f"msg-{now}-{short}"


def is_api_contract_task(task: dict) -> bool:
    route = detect_route(task)
    if route in {BACKEND_CONTRACT_ROUTE, FRONTEND_STRUCTURED_CONTRACT_ROUTE}:
        return True

    related_document_id = (task.get("related_document_id") or "").strip().lower()
    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            related_document_id,
        ]
    ).lower()
    mentions_contract = (
        related_document_id == API_CONTRACT_DOCUMENT_ID
        or "api contract" in searchable_text
        or "api-contract" in searchable_text
    )
    is_followup_implementation = any(
        marker in searchable_text
        for marker in (
            "endpoints from shared api contract",
            "client from shared api contract",
            "using the finalized shared api-contract",
            "against the finalized shared api-contract",
        )
    )
    is_contract_authoring = any(
        marker in searchable_text
        for marker in ("draft", "review", "update", "section")
    )
    return mentions_contract and is_contract_authoring and not is_followup_implementation


def is_backend_implementation_task(task: dict) -> bool:
    route = detect_route(task)
    if route == BACKEND_IMPLEMENTATION_ROUTE:
        return True

    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).lower()
    return "backend endpoints from shared api contract" in searchable_text


def is_frontend_implementation_task(task: dict) -> bool:
    route = detect_route(task)
    if route == FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE:
        return True

    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).lower()
    return "frontend client from shared api contract" in searchable_text


def is_notes_app_task(task: dict) -> bool:
    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).lower()
    return "notes app" in searchable_text or "/api/notes" in searchable_text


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
            f"Updated by: codex-backend",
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
            f"Updated by: gemini-frontend",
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
        project_name=task.get("project_name") or "voice-assistant",
        title="Shared API Contract",
        document_type="api_contract",
        storage_type="db",
        source_agent_id=agent_id,
        build_content=build_content,
    )
    return API_CONTRACT_DOCUMENT_ID


def write_generated_artifact(path: Path, content: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path.relative_to(Path(__file__).resolve().parent))


def backend_code_artifact_path_for_task(task: dict) -> Path:
    if is_notes_app_task(task):
        return NOTES_BACKEND_CODE_ARTIFACT_PATH
    return BACKEND_CODE_ARTIFACT_PATH


def build_notes_backend_code_artifact(task: dict, api_contract: dict) -> str:
    version = api_contract.get("version")
    return "\n".join(
        [
            '"""Generated in-memory notes backend artifact from the shared api-contract."""',
            "",
            "from __future__ import annotations",
            "",
            "from datetime import datetime, timezone",
            "from typing import Any",
            "import uuid",
            "",
            f'API_CONTRACT_VERSION = "{version}"',
            f'SOURCE_TASK_ID = "{task["task_id"]}"',
            'NOTES_STORAGE_KIND = "memory"',
            "",
            "NOTES: list[dict[str, Any]] = []",
            "",
            "def utc_now() -> str:",
            "    return datetime.now(timezone.utc).isoformat()",
            "",
            "def list_notes() -> list[dict[str, Any]]:",
            "    return list(reversed(NOTES))",
            "",
            "def validate_note_payload(payload: dict[str, Any]) -> None:",
            "    title = str(payload.get(\"title\", \"\")).strip()",
            "    content = str(payload.get(\"content\", \"\")).strip()",
            "    if not title or not content:",
            "        raise ValueError(\"Both `title` and `content` are required.\")",
            "",
            "def create_note(payload: dict[str, Any]) -> dict[str, Any]:",
            "    validate_note_payload(payload)",
            "    note = {",
            '        "id": uuid.uuid4().hex[:8],',
            '        "title": str(payload["title"]).strip(),',
            '        "content": str(payload["content"]).strip(),',
            '        "created_at": utc_now(),',
            "    }",
            "    NOTES.append(note)",
            "    return note",
            "",
            "def build_list_response() -> list[dict[str, Any]]:",
            "    return list_notes()",
            "",
            "def build_create_response(payload: dict[str, Any]) -> dict[str, Any]:",
            "    return create_note(payload)",
            "",
            "if __name__ == \"__main__\":",
            "    sample = build_create_response({\"title\": \"Sample\", \"content\": \"Generated note.\"})",
            "    print(sample)",
            "    print(build_list_response())",
        ]
    )


def build_backend_code_artifact(task: dict, api_contract: dict) -> str:
    if is_notes_app_task(task):
        return build_notes_backend_code_artifact(task, api_contract)
    version = api_contract.get("version")
    return "\n".join(
        [
            '"""Generated backend API stub from the shared api-contract."""',
            "",
            "from __future__ import annotations",
            "",
            "from typing import Any",
            "from urllib.parse import urlencode",
            "",
            f'API_CONTRACT_VERSION = "{version}"',
            f'SOURCE_TASK_ID = "{task["task_id"]}"',
            "",
            "TASK_POLLING_ROUTE = \"/api/agents/{agent_id}/tasks\"",
            "TASK_UPDATE_ROUTE = \"/api/tasks/{task_id}/updates\"",
            "",
            "def build_task_polling_path(agent_id: str, status: str = \"todo\", limit: int = 10) -> str:",
            "    params = urlencode({\"status\": status, \"limit\": limit})",
            "    return TASK_POLLING_ROUTE.format(agent_id=agent_id) + f\"?{params}\"",
            "",
            "def build_task_update_payload(",
            "    *,",
            "    source_agent_id: str,",
            "    status: str,",
            "    summary: str,",
            "    related_document_id: str | None = None,",
            ") -> dict[str, Any]:",
            "    payload: dict[str, Any] = {",
            '        "source_agent_id": source_agent_id,',
            '        "status": status,',
            '        "summary": summary,',
            "    }",
            "    if related_document_id:",
            '        payload["related_document_id"] = related_document_id',
            "    return payload",
            "",
            "def build_task_update_response(message_id: str) -> dict[str, Any]:",
            '    return {"message_id": message_id, "accepted": True}',
            "",
            "if __name__ == \"__main__\":",
            "    print(build_task_polling_path(agent_id=\"codex-backend\"))",
            "    print(build_task_update_payload(",
            "        source_agent_id=\"codex-backend\",",
            "        status=\"done\",",
            "        summary=\"task completed\",",
            "        related_document_id=\"api-contract\",",
            "    ))",
            "    print(build_task_update_response(message_id=\"msg-sample\"))",
        ]
    )


def build_frontend_code_artifact(task: dict, api_contract: dict) -> str:
    version = api_contract.get("version")
    return "\n".join(
        [
            "// Generated frontend client stub from the shared api-contract.",
            "",
            f'export const API_CONTRACT_VERSION = "{version}";',
            f'export const SOURCE_TASK_ID = "{task["task_id"]}";',
            "",
            "export type TaskStatus = \"todo\" | \"doing\" | \"done\" | \"blocked\" | \"review\";",
            "",
            "export interface TaskItem {",
            "  task_id: string;",
            "  title: string;",
            "  description: string;",
            "  priority: number;",
            "  task_type: string;",
            "  related_document_id?: string;",
            "}",
            "",
            "export interface TaskUpdatePayload {",
            "  source_agent_id: string;",
            "  status: TaskStatus;",
            "  summary: string;",
            "  related_document_id?: string;",
            "}",
            "",
            "export interface TaskUpdateResponse {",
            "  message_id: string;",
            "  accepted: boolean;",
            "}",
            "",
            "export async function fetchTasks(",
            "  baseUrl: string,",
            "  agentId: string,",
            "  status: TaskStatus = \"todo\",",
            "  limit = 10,",
            "): Promise<TaskItem[]> {",
            "  const params = new URLSearchParams({ status, limit: String(limit) });",
            "  const response = await fetch(`${baseUrl}/api/agents/${agentId}/tasks?${params.toString()}`);",
            "  if (!response.ok) {",
            "    throw new Error(`Task polling failed: ${response.status}`);",
            "  }",
            "  return (await response.json()) as TaskItem[];",
            "}",
            "",
            "export async function submitTaskUpdate(",
            "  baseUrl: string,",
            "  taskId: string,",
            "  payload: TaskUpdatePayload,",
            "): Promise<TaskUpdateResponse> {",
            "  const response = await fetch(`${baseUrl}/api/tasks/${taskId}/updates`, {",
            "    method: \"POST\",",
            "    headers: { \"Content-Type\": \"application/json\" },",
            "    body: JSON.stringify(payload),",
            "  });",
            "  if (!response.ok) {",
            "    throw new Error(`Task update failed: ${response.status}`);",
            "  }",
            "  return (await response.json()) as TaskUpdateResponse;",
            "}",
        ]
    )


def build_backend_implementation_document(task: dict, api_contract: dict, artifact_relative_path: str) -> str:
    version = api_contract.get("version")
    backend_block = extract_contract_block(api_contract.get("content") or "", "backend")
    if is_notes_app_task(task):
        return "\n".join(
            [
                "# Backend Implementation Plan",
                "",
                f"Source task: {task['task_id']} | {task['title']}",
                f"Based on api-contract version: {version}",
                "",
                "## Implementation Scope",
                "",
                "- Build an in-memory notes backend for `GET /api/notes` and `POST /api/notes`.",
                "- Keep the implementation minimal and aligned with the notes contract.",
                "",
                "## Contract Snapshot",
                "",
                backend_block,
                "",
                "## Generated Artifact",
                "",
                f"- `{artifact_relative_path}`",
                "",
                "## Backend Delivery Checklist",
                "",
                "- Store notes in memory only for this prototype flow.",
                "- Return note objects with `id`, `title`, `content`, and `created_at`.",
                "- Reject empty title/content with a clear validation error.",
                "- Keep list/create behavior deterministic so the frontend proposal can target stable responses.",
                "",
                "## Validation Notes",
                "",
                "- Confirm list responses are returned newest-first or document the chosen ordering clearly.",
                "- Confirm create responses return the stored note shape instead of a transport-only acknowledgement.",
            ]
        )
    return "\n".join(
        [
            "# Backend Implementation Plan",
            "",
            f"Source task: {task['task_id']} | {task['title']}",
            f"Based on api-contract version: {version}",
            "",
            "## Implementation Scope",
            "",
            "- Implement task polling and task update endpoints defined in the shared API contract.",
            "- Keep request/response fields aligned with the contract before wiring real business logic.",
            "",
            "## Contract Snapshot",
            "",
            backend_block,
            "",
            "## Generated Artifact",
            "",
            f"- `{artifact_relative_path}`",
            "",
            "## Backend Delivery Checklist",
            "",
            "- Add a polling handler for `GET /api/agents/{agent_id}/tasks` with `status` and `limit` query params.",
            "- Add an update handler for `POST /api/tasks/{task_id}/updates` that writes `task_update` messages.",
            "- Return `message_id` in the task update response for traceability.",
            "- Preserve `related_document_id` so downstream agents can follow shared documents.",
            "",
            "## Validation Notes",
            "",
            "- Confirm polling order matches current worker assumptions.",
            "- Confirm task update writes still keep supervisor startup resume / sync summary flow intact.",
        ]
    )


def build_frontend_implementation_document(task: dict, api_contract: dict) -> str:
    version = api_contract.get("version")
    frontend_block = extract_contract_block(api_contract.get("content") or "", "frontend")
    return "\n".join(
        [
            "# Frontend Implementation Plan",
            "",
            f"Source task: {task['task_id']} | {task['title']}",
            f"Based on api-contract version: {version}",
            "",
            "## Implementation Scope",
            "",
            "- Build the client-side polling/update behavior against the shared API contract.",
            "- Keep the worker or UI shell tolerant to forward-compatible fields.",
            "",
            "## Contract Snapshot",
            "",
            frontend_block,
            "",
            "## Generated Artifact",
            "",
            f"- `generated/{FRONTEND_CODE_ARTIFACT_PATH.name}`",
            "",
            "## Frontend Delivery Checklist",
            "",
            "- Poll task list using stable ordering and preserve `task_id` as the primary client key.",
            "- Surface `related_document_id` so operators can jump to shared docs such as `api-contract`.",
            "- Persist or display `message_id` after task update submission as an acknowledgement handle.",
            "- Ignore unknown response fields without breaking rendering.",
            "",
            "## Validation Notes",
            "",
            "- Verify the client can tolerate added fields without a deploy-order dependency.",
            "- Verify shared document references remain visible after polling refreshes.",
        ]
    )


def write_document(
    *,
    document_id: str,
    title: str,
    document_type: str,
    content: str,
    source_agent_id: str,
    project_name: str,
) -> str:
    update_document_with_lock(
        document_id=document_id,
        project_name=project_name,
        title=title,
        document_type=document_type,
        storage_type="db",
        source_agent_id=source_agent_id,
        build_content=lambda _current: content,
    )
    return document_id


def handle_implementation_task(agent_id: str, task: dict) -> tuple[str, str, str | None, str]:
    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    title = task["title"]
    description = task.get("description") or ""
    task_id = task["task_id"]

    if not api_contract:
        reply_title = f"Task blocked: {title}"
        reply_content = (
            f"[{agent_id}] could not complete assigned task.\n\n"
            f"Task ID: {task_id}\n"
            f"Title: {title}\n"
            f"Description: {description}\n\n"
            "Blocker: required shared document `api-contract` does not exist.\n"
            "Next step: supervisor should restore or re-seed the API contract flow."
        )
        return reply_title, reply_content, API_CONTRACT_DOCUMENT_ID, "blocked"

    backend_ready = has_contract_content(extract_contract_block(api_contract.get("content") or "", "backend"))
    frontend_ready = has_contract_content(extract_contract_block(api_contract.get("content") or "", "frontend"))
    if not (backend_ready and frontend_ready):
        reply_title = f"Task blocked: {title}"
        reply_content = (
            f"[{agent_id}] could not complete assigned task.\n\n"
            f"Task ID: {task_id}\n"
            f"Title: {title}\n"
            f"Description: {description}\n\n"
            f"Blocker: shared document `api-contract` is incomplete (backend_ready={backend_ready}, frontend_ready={frontend_ready}).\n"
            "Next step: supervisor should wait for both contract sections before implementation."
        )
        return reply_title, reply_content, API_CONTRACT_DOCUMENT_ID, "blocked"

    if is_backend_implementation_task(task):
        backend_artifact_path = backend_code_artifact_path_for_task(task)
        artifact_path = write_generated_artifact(
            backend_artifact_path,
            build_backend_code_artifact(task, api_contract),
        )
        related_document_id = write_document(
            document_id=BACKEND_IMPLEMENTATION_DOCUMENT_ID,
            title="Backend Implementation Plan",
            document_type="spec",
            content=build_backend_implementation_document(task, api_contract, artifact_path),
            source_agent_id=agent_id,
            project_name=task.get("project_name") or "voice-assistant",
        )
        contribution = "backend implementation plan"
    else:
        artifact_path = write_generated_artifact(
            FRONTEND_CODE_ARTIFACT_PATH,
            build_frontend_code_artifact(task, api_contract),
        )
        related_document_id = write_document(
            document_id=FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
            title="Frontend Implementation Plan",
            document_type="design",
            content=build_frontend_implementation_document(task, api_contract),
            source_agent_id=agent_id,
            project_name=task.get("project_name") or "voice-assistant",
        )
        contribution = "frontend implementation plan"

    reply_title = f"Task completed: {title}"
    reply_content = (
        f"[{agent_id}] completed assigned task.\n\n"
        f"Task ID: {task_id}\n"
        f"Title: {title}\n"
        f"Description: {description}\n\n"
        f"Shared dependency used: {API_CONTRACT_DOCUMENT_ID}\n"
        f"Implementation artifact updated: {related_document_id}\n"
        f"Code artifact generated: {artifact_path}\n"
        f"Contribution: {contribution}\n"
        "Status: done\n"
        "Next step: supervisor review implementation artifacts and decide follow-up work."
    )
    return reply_title, reply_content, related_document_id, "done"


def handle_task(agent_id: str, task: dict) -> tuple[str, str, str | None, str]:
    title = task["title"]
    description = task.get("description") or ""
    task_id = task["task_id"]
    related_document_id = task.get("related_document_id")

    reply_title = f"Task completed: {title}"

    if is_api_contract_task(task):
        related_document_id = update_shared_api_contract(agent_id, task)
        contribution = "backend draft" if agent_id == "codex-backend" else "frontend review"
        reply_content = (
            f"[{agent_id}] completed assigned task.\n\n"
            f"Task ID: {task_id}\n"
            f"Title: {title}\n"
            f"Description: {description}\n\n"
            f"Shared document updated: {related_document_id}\n"
            f"Contribution: {contribution}\n"
            "Status: done\n"
            "Next step: supervisor review shared API contract and seed follow-up work."
        )
        return reply_title, reply_content, related_document_id, "done"

    if is_backend_implementation_task(task) or is_frontend_implementation_task(task):
        return handle_implementation_task(agent_id, task)

    reply_content = (
        f"[{agent_id}] completed assigned task.\n\n"
        f"Task ID: {task_id}\n"
        f"Title: {title}\n"
        f"Description: {description}\n\n"
        "Status: done\n"
        "Next step: supervisor review."
    )
    return reply_title, reply_content, related_document_id, "done"


def run_worker(agent_id: str) -> None:
    agent = get_agent_by_agent_id(agent_id)
    if not agent:
        raise RuntimeError(f"Agent not found: {agent_id}")

    print(f"=== Agent boot: {agent['agent_id']} ===")

    resume = get_startup_resume(agent_id)
    if resume:
        print("\n--- STARTUP RESUME ---")
        print(resume["content"])
        print("----------------------\n")

    tasks = fetch_todo_tasks(agent_id, limit=10, project_name=PRIMARY_PROJECT_NAME)
    print(f"Pending tasks: {len(tasks)}")

    for task in tasks:
        print(f"Processing {task['task_id']} | {task['title']}")
        mark_task_doing(task["task_id"])

        reply_title, reply_content, related_document_id, task_status = handle_task(agent_id, task)
        if task_status == "blocked":
            mark_task_blocked(task["task_id"], reply_content)
        else:
            mark_task_done(task["task_id"], reply_content)

        insert_reply_message(
            message_id=generate_message_id(),
            from_agent_id=agent_id,
            to_agent_id="codex-supervisor",
            message_type="task_update",
            title=reply_title,
            content=reply_content,
            correlation_id=task["task_id"],
            related_document_id=related_document_id,
            priority=5,
        )

        print(f"Completed and reported {task['task_id']}")

    print("\nDone.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python worker.py <agent_id>")
        print("Example: python worker.py codex-backend")
        print("Example: python worker.py gemini-frontend")
        raise SystemExit(1)

    run_worker(sys.argv[1])
