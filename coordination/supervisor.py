from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from db import (
    count_open_tasks,
    create_task,
    fetch_all_tasks,
    fetch_next_task_number,
    fetch_supervisor_updates_for_project,
    get_agent_by_agent_id,
    get_document,
    get_startup_resume,
    mark_message_processed,
    upsert_document,
    update_document_with_lock,
)
from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    BACKEND_IMPLEMENTATION_ROUTE,
    FRONTEND_AGENTIC_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
    detect_route,
    db_task_type_for_route,
    embed_route_in_description,
    frontend_execution_mode,
)
from worker import build_backend_contract_block, build_frontend_contract_block, render_api_contract_document

API_CONTRACT_DOCUMENT_ID = "api-contract"
BACKEND_IMPLEMENTATION_DOCUMENT_ID = "backend-implementation-plan"
FRONTEND_IMPLEMENTATION_DOCUMENT_ID = "frontend-implementation-plan"
INTEGRATION_REVIEW_DOCUMENT_ID = "integration-review-package"
PRIMARY_PROJECT_NAME = "voice-assistant"
BACKEND_CONTRACT_TASK_TITLE = "Implement backend API contract draft"
FRONTEND_CONTRACT_TASK_TITLE = "Implement frontend API contract draft review"
BACKEND_IMPLEMENTATION_TASK_TITLE = "Implement backend endpoints from shared API contract"
FRONTEND_IMPLEMENTATION_TASK_TITLE = "Implement frontend client from shared API contract"
FRONTEND_AGENTIC_FOLLOWUP_SUFFIX = " [agentic follow-up]"
GENERATED_DIR = Path(__file__).resolve().parent / "generated"
AGENTIC_PROPOSAL_DIR = GENERATED_DIR / "agentic" / "proposals"
BACKEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "backend_api.py"
FRONTEND_CODE_ARTIFACT_PATH = GENERATED_DIR / "frontend_client.ts"


def extract_contract_block(content: str, block_name: str) -> str:
    pattern = rf"<!-- BEGIN:{block_name} -->(.*?)<!-- END:{block_name} -->"
    match = re.search(pattern, content, flags=re.DOTALL)
    if not match:
        return ""
    return match.group(1).strip()


def has_contract_content(block_content: str) -> bool:
    stripped = block_content.strip()
    return bool(stripped) and not stripped.startswith("_Pending ")


def get_api_contract_status(document: dict | None) -> dict[str, object]:
    if not document:
        return {
            "exists": False,
            "version": None,
            "updated_at": None,
            "source_agent": None,
            "backend_ready": False,
            "frontend_ready": False,
            "well_formed": False,
        }

    content = document.get("content") or ""
    backend_block = extract_contract_block(content, "backend")
    frontend_block = extract_contract_block(content, "frontend")
    well_formed = all(
        marker in content
        for marker in (
            "<!-- BEGIN:backend -->",
            "<!-- END:backend -->",
            "<!-- BEGIN:frontend -->",
            "<!-- END:frontend -->",
        )
    )
    return {
        "exists": True,
        "version": document.get("version"),
        "updated_at": document.get("updated_at"),
        "source_agent": document.get("source_agent"),
        "backend_ready": has_contract_content(backend_block),
        "frontend_ready": has_contract_content(frontend_block),
        "well_formed": well_formed,
    }


def build_empty_api_contract_document() -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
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
        "_Pending backend draft._",
        "<!-- END:backend -->",
        "",
        "## Frontend Review",
        "",
        "<!-- BEGIN:frontend -->",
        "_Pending frontend review._",
        "<!-- END:frontend -->",
        "",
        "## Alignment Status",
        "",
        "- Backend section: pending",
        "- Frontend section: pending",
        "- Supervisor can seed implementation tasks: no",
    ]
    return "\n".join(lines)


def ensure_api_contract_document(source_agent_id: str) -> dict[str, object]:
    document = get_document(API_CONTRACT_DOCUMENT_ID)
    if document:
        return document

    upsert_document(
        document_id=API_CONTRACT_DOCUMENT_ID,
        project_name="voice-assistant",
        title="Shared API Contract",
        document_type="api_contract",
        storage_type="db",
        content=build_empty_api_contract_document(),
        source_agent_id=source_agent_id,
    )
    print("Initialized shared document: api-contract")
    return get_document(API_CONTRACT_DOCUMENT_ID) or {}


def latest_task_by_route(tasks: list[dict], route: str) -> dict | None:
    matching = [task for task in tasks if detect_route(task) == route]
    if not matching:
        return None
    return matching[-1]


def repair_api_contract_document(tasks: list[dict], source_agent_id: str) -> dict[str, object]:
    document = ensure_api_contract_document(source_agent_id)
    status = get_api_contract_status(document)
    if status["well_formed"]:
        return document

    backend_task = latest_task_by_route(tasks, BACKEND_CONTRACT_ROUTE)
    frontend_task = latest_task_by_route(tasks, FRONTEND_STRUCTURED_CONTRACT_ROUTE)
    backend_block = build_backend_contract_block(backend_task) if backend_task else ""
    frontend_block = build_frontend_contract_block(frontend_task) if frontend_task else ""

    rebuilt_content = render_api_contract_document(backend_block, frontend_block)
    update_document_with_lock(
        document_id=API_CONTRACT_DOCUMENT_ID,
        project_name=PRIMARY_PROJECT_NAME,
        title="Shared API Contract",
        document_type="api_contract",
        storage_type="db",
        source_agent_id=source_agent_id,
        build_content=lambda _current: rebuilt_content,
    )
    print("Repaired malformed shared document: api-contract")
    return get_document(API_CONTRACT_DOCUMENT_ID) or {}


def get_document_status(document: dict | None) -> dict[str, object]:
    if not document:
        return {
            "exists": False,
            "version": None,
            "source_agent": None,
        }
    return {
        "exists": True,
        "version": document.get("version"),
        "source_agent": document.get("source_agent"),
    }


def get_file_status(path: Path) -> dict[str, object]:
    return {
        "exists": path.exists(),
        "path": str(path.relative_to(Path(__file__).resolve().parent)),
    }


def list_agentic_proposals() -> list[str]:
    root = Path(__file__).resolve().parent
    if not AGENTIC_PROPOSAL_DIR.exists():
        return []

    files: list[str] = []
    for path in sorted(AGENTIC_PROPOSAL_DIR.rglob("*")):
        if path.is_file():
            files.append(str(path.relative_to(root)))
    return files


def summarize_document_lines(content: str, limit: int = 4) -> list[str]:
    lines: list[str] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("<!--") and line.endswith("-->"):
            continue
        if line.startswith("Updated at:"):
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        lines.append(line)
        if len(lines) >= limit:
            break
    return lines


def task_lane_summary(task: dict) -> str:
    route = detect_route(task)
    task_type = task.get("task_type") or "unknown"
    if task_type != "frontend":
        return f"type={task_type}"
    mode = frontend_execution_mode(task)
    if route:
        return f"type={task_type} | mode={mode} | route={route}"
    return f"type={task_type} | mode={mode}"


def build_frontend_lane_lines(tasks: list[dict]) -> list[str]:
    frontend_tasks = [task for task in tasks if (task.get("task_type") or "").lower() == "frontend"]
    if not frontend_tasks:
        return ["No frontend tasks."]

    open_frontend_tasks = [task for task in frontend_tasks if task.get("status") in {"todo", "doing", "blocked", "review"}]
    structured_open = [task for task in open_frontend_tasks if frontend_execution_mode(task) == "structured"]
    agentic_open = [task for task in open_frontend_tasks if frontend_execution_mode(task) == "agentic"]
    rerouted = [
        task
        for task in agentic_open
        if FRONTEND_AGENTIC_FOLLOWUP_SUFFIX.strip() in (task.get("title") or "")
    ]

    lines = [
        f"- Open structured frontend tasks: {len(structured_open)}",
        f"- Open agentic frontend tasks: {len(agentic_open)}",
        f"- Auto-rerouted agentic follow-ups: {len(rerouted)}",
    ]

    for task in open_frontend_tasks:
        route = detect_route(task) or "legacy"
        lines.append(
            f"- [{task['status']}] {task['task_id']} | mode={frontend_execution_mode(task)} | route={route} | {task['title']}"
        )
    return lines


def is_wrong_execution_mode_blocker(message: dict) -> bool:
    if message.get("from_agent") != "gemini-frontend":
        return False
    content = (message.get("content") or "").lower()
    title = (message.get("title") or "").lower()
    return (
        "structured frontend tasks only" in content
        and "task blocked:" in title
    )


def find_open_agentic_followup(tasks: list[dict], original_task_id: str) -> dict | None:
    expected_marker = f"Source task: {original_task_id}"
    for task in tasks:
        if task.get("status") not in {"todo", "doing", "blocked", "review"}:
            continue
        if detect_route(task) != FRONTEND_AGENTIC_ROUTE:
            continue
        description = task.get("description") or ""
        if expected_marker in description:
            return task
    return None


def maybe_create_agentic_followup(message: dict, tasks: list[dict]) -> str | None:
    if not is_wrong_execution_mode_blocker(message):
        return None

    correlation_id = message.get("correlation_id")
    if not correlation_id:
        return None

    original_task = next((task for task in tasks if task.get("task_id") == correlation_id), None)
    if not original_task:
        return None

    if detect_route(original_task) != FRONTEND_AGENTIC_ROUTE:
        return None

    existing_followup = find_open_agentic_followup(tasks, correlation_id)
    if existing_followup:
        print(
            f"Agentic follow-up already open for {correlation_id}: {existing_followup['task_id']}"
        )
        return existing_followup["task_id"]

    task_id = f"task-{fetch_next_task_number():06d}"
    followup_title = original_task["title"]
    if FRONTEND_AGENTIC_FOLLOWUP_SUFFIX.strip() not in followup_title:
        followup_title = f"{followup_title}{FRONTEND_AGENTIC_FOLLOWUP_SUFFIX}"

    followup_description = embed_route_in_description(
        "\n".join(
            [
                f"Source task: {correlation_id}",
                original_task.get("description") or "",
                "This follow-up was auto-created by supervisor after the structured frontend worker rejected the task due to execution mode mismatch.",
            ]
        ).strip(),
        FRONTEND_AGENTIC_ROUTE,
    )
    create_task(
        task_id=task_id,
        project_name=original_task["project_name"],
        title=followup_title,
        description=followup_description,
        task_type=db_task_type_for_route(FRONTEND_AGENTIC_ROUTE),
        priority=original_task.get("priority") or 3,
        creator_agent_id="codex-supervisor",
        assignee_agent_id="gemini-frontend",
        reviewer_agent_id="codex-supervisor",
        related_document_id=original_task.get("related_document_id"),
    )
    tasks.append(
        {
            "task_id": task_id,
            "project_name": original_task["project_name"],
            "title": followup_title,
            "description": followup_description,
            "task_type": db_task_type_for_route(FRONTEND_AGENTIC_ROUTE),
            "status": "todo",
            "priority": original_task.get("priority") or 3,
            "related_document_id": original_task.get("related_document_id"),
            "assignee_agent": "gemini-frontend",
        }
    )
    print(f"Created agentic follow-up task: {task_id} for {correlation_id}")
    return task_id


def build_integration_review_package(
    tasks: list[dict],
    api_contract: dict,
    backend_implementation: dict,
    frontend_implementation: dict,
) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    relevant_titles = {
        BACKEND_CONTRACT_TASK_TITLE,
        FRONTEND_CONTRACT_TASK_TITLE,
        BACKEND_IMPLEMENTATION_TASK_TITLE,
        FRONTEND_IMPLEMENTATION_TASK_TITLE,
    }
    relevant_tasks = [task for task in tasks if task.get("title") in relevant_titles]
    open_relevant_tasks = [
        task for task in relevant_tasks if task.get("status") in {"todo", "doing", "blocked", "review"}
    ]
    backend_code_artifact = get_file_status(BACKEND_CODE_ARTIFACT_PATH)
    frontend_code_artifact = get_file_status(FRONTEND_CODE_ARTIFACT_PATH)
    acceptance_ready = (
        len(open_relevant_tasks) == 0
        and backend_code_artifact["exists"]
        and frontend_code_artifact["exists"]
    )

    lines = [
        "# Integration Review Package",
        "",
        f"Updated at: {now}",
        "",
        "## Acceptance Summary",
        "",
        f"- Shared API contract version: {api_contract.get('version')}",
        f"- Backend implementation plan version: {backend_implementation.get('version')}",
        f"- Frontend implementation plan version: {frontend_implementation.get('version')}",
        f"- Relevant tasks completed: {len(relevant_tasks) - len(open_relevant_tasks)}/{len(relevant_tasks)}",
        f"- Backend code artifact: {backend_code_artifact['path']} ({'present' if backend_code_artifact['exists'] else 'missing'})",
        f"- Frontend code artifact: {frontend_code_artifact['path']} ({'present' if frontend_code_artifact['exists'] else 'missing'})",
        f"- Acceptance decision: {'accepted for delivery handoff' if acceptance_ready else 'pending follow-up'}",
        "",
        "## Reviewed Artifacts",
        "",
        f"### {API_CONTRACT_DOCUMENT_ID}",
        f"- Updated by: {api_contract.get('source_agent')}",
    ]

    for line in summarize_document_lines(api_contract.get("content") or ""):
        lines.append(f"- {line}")

    lines.extend(
        [
            "",
            f"### {BACKEND_IMPLEMENTATION_DOCUMENT_ID}",
            f"- Updated by: {backend_implementation.get('source_agent')}",
        ]
    )
    for line in summarize_document_lines(backend_implementation.get("content") or ""):
        lines.append(f"- {line}")

    lines.extend(
        [
            "",
            f"### {FRONTEND_IMPLEMENTATION_DOCUMENT_ID}",
            f"- Updated by: {frontend_implementation.get('source_agent')}",
        ]
    )
    for line in summarize_document_lines(frontend_implementation.get("content") or ""):
        lines.append(f"- {line}")

    lines.extend(
        [
            "",
            "## Generated Code Artifacts",
            "",
            f"- {backend_code_artifact['path']}: {'present' if backend_code_artifact['exists'] else 'missing'}",
            f"- {frontend_code_artifact['path']}: {'present' if frontend_code_artifact['exists'] else 'missing'}",
        ]
    )

    lines.extend(["", "## Recommended Next Actions", ""])
    if acceptance_ready:
        lines.extend(
            [
                "- Start integrating the generated backend and frontend stubs into the real runtime entry points.",
                "- Keep future changes synchronized by revising `api-contract` before changing request/response fields.",
                "- Use this package as the handoff document for code delivery and verification.",
            ]
        )
    else:
        lines.extend(
            [
                "- Resolve remaining open or blocked tasks before delivery handoff.",
                "- Refresh implementation plans after any API contract changes.",
                "- Ensure both generated code artifacts exist before final acceptance.",
            ]
        )

    return "\n".join(lines)


def maybe_refresh_integration_review_package(
    tasks: list[dict],
    api_contract: dict | None,
    backend_implementation: dict | None,
    frontend_implementation: dict | None,
) -> dict | None:
    if not (api_contract and backend_implementation and frontend_implementation):
        return None

    relevant_titles = {
        BACKEND_CONTRACT_TASK_TITLE,
        FRONTEND_CONTRACT_TASK_TITLE,
        BACKEND_IMPLEMENTATION_TASK_TITLE,
        FRONTEND_IMPLEMENTATION_TASK_TITLE,
    }
    open_relevant_tasks = [
        task
        for task in tasks
        if task.get("title") in relevant_titles and task.get("status") in {"todo", "doing", "blocked", "review"}
    ]
    if open_relevant_tasks:
        return None

    upsert_document(
        document_id=INTEGRATION_REVIEW_DOCUMENT_ID,
        project_name="voice-assistant",
        title="Integration Review Package",
        document_type="decision_log",
        storage_type="db",
        content=build_integration_review_package(
            tasks,
            api_contract,
            backend_implementation,
            frontend_implementation,
        ),
        source_agent_id="codex-supervisor",
    )
    return get_document(INTEGRATION_REVIEW_DOCUMENT_ID)


def build_sync_summary(
    messages: list[dict],
    tasks: list[dict],
    api_contract: dict | None,
    backend_implementation: dict | None,
    frontend_implementation: dict | None,
    integration_review: dict | None,
) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    api_contract_status = get_api_contract_status(api_contract)
    backend_implementation_status = get_document_status(backend_implementation)
    frontend_implementation_status = get_document_status(frontend_implementation)
    integration_review_status = get_document_status(integration_review)
    backend_code_artifact = get_file_status(BACKEND_CODE_ARTIFACT_PATH)
    frontend_code_artifact = get_file_status(FRONTEND_CODE_ARTIFACT_PATH)
    agentic_proposals = list_agentic_proposals()
    lines = [
        "# Project Sync Summary",
        "",
        f"Updated at: {now}",
        "",
        "## Task Overview",
        "",
    ]

    if not tasks:
        lines.append("No tasks.")
    else:
        for task in tasks:
            lines.append(
                f"- [{task['status']}] {task['task_id']} | {task['title']} | assignee={task.get('assignee_agent')} | {task_lane_summary(task)}"
            )

    lines.extend(["", "## Frontend Execution Lanes", ""])
    lines.extend(build_frontend_lane_lines(tasks))

    lines.extend(["", "## Shared Documents", ""])

    if not api_contract_status["exists"]:
        lines.append("- api-contract: not created yet")
    else:
        if not api_contract_status["well_formed"]:
            next_gate_line = "- Next seeding gate: repair malformed api-contract document"
        elif not (api_contract_status["backend_ready"] and api_contract_status["frontend_ready"]):
            next_gate_line = "- Next seeding gate: wait for both backend/frontend contract updates"
        elif (
            backend_implementation_status["exists"]
            and frontend_implementation_status["exists"]
            and backend_code_artifact["exists"]
            and frontend_code_artifact["exists"]
        ):
            next_gate_line = "- Next seeding gate: implementation artifacts already ready"
        else:
            next_gate_line = "- Next seeding gate: implementation tasks allowed"

        lines.extend(
            [
                f"### {API_CONTRACT_DOCUMENT_ID}",
                f"- Version: {api_contract_status['version']}",
                f"- Updated by: {api_contract_status['source_agent']}",
                f"- Structure: {'valid' if api_contract_status['well_formed'] else 'malformed'}",
                f"- Backend section: {'ready' if api_contract_status['backend_ready'] else 'pending'}",
                f"- Frontend section: {'ready' if api_contract_status['frontend_ready'] else 'pending'}",
                next_gate_line,
            ]
        )

    if not backend_implementation_status["exists"]:
        lines.append(f"- {BACKEND_IMPLEMENTATION_DOCUMENT_ID}: not created yet")
    else:
        lines.extend(
            [
                f"### {BACKEND_IMPLEMENTATION_DOCUMENT_ID}",
                f"- Version: {backend_implementation_status['version']}",
                f"- Updated by: {backend_implementation_status['source_agent']}",
            ]
        )

    if not frontend_implementation_status["exists"]:
        lines.append(f"- {FRONTEND_IMPLEMENTATION_DOCUMENT_ID}: not created yet")
    else:
        lines.extend(
            [
                f"### {FRONTEND_IMPLEMENTATION_DOCUMENT_ID}",
                f"- Version: {frontend_implementation_status['version']}",
                f"- Updated by: {frontend_implementation_status['source_agent']}",
            ]
        )

    if not integration_review_status["exists"]:
        lines.append(f"- {INTEGRATION_REVIEW_DOCUMENT_ID}: not created yet")
    else:
        lines.extend(
            [
                f"### {INTEGRATION_REVIEW_DOCUMENT_ID}",
                f"- Version: {integration_review_status['version']}",
                f"- Updated by: {integration_review_status['source_agent']}",
            ]
        )

    lines.extend(
        [
            "",
            "## Generated Code Artifacts",
            "",
            f"- {backend_code_artifact['path']}: {'present' if backend_code_artifact['exists'] else 'missing'}",
            f"- {frontend_code_artifact['path']}: {'present' if frontend_code_artifact['exists'] else 'missing'}",
        ]
    )

    lines.extend(["", "## Agentic Proposals", ""])
    if not agentic_proposals:
        lines.append("No pending agentic proposal artifacts.")
    else:
        lines.append(f"- Pending proposal artifacts: {len(agentic_proposals)}")
        for proposal_path in agentic_proposals[:10]:
            lines.append(f"- {proposal_path}")
        if len(agentic_proposals) > 10:
            lines.append(f"- ... {len(agentic_proposals) - 10} more")

    lines.extend(["", "## Incoming Updates", ""])

    if not messages:
        lines.append("No new updates.")
    else:
        for msg in messages:
            lines.extend(
                [
                    f"### {msg['message_id']}",
                    f"- From: {msg.get('from_agent')}",
                    f"- Type: {msg.get('message_type')}",
                    f"- Title: {msg.get('title')}",
                    f"- Correlation: {msg.get('correlation_id')}",
                    "",
                    msg.get("content") or "",
                    "",
                ]
            )

    return "\n".join(lines)


def maybe_seed_tasks(pending_update_count: int) -> None:
    if pending_update_count > 0:
        print(f"Pending updates exist: {pending_update_count}, skip seeding new tasks.")
        return

    open_task_count = count_open_tasks(project_name=PRIMARY_PROJECT_NAME)
    if open_task_count > 0:
        print(f"Open tasks already exist: {open_task_count}")
        return

    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    api_contract_status = get_api_contract_status(api_contract)
    backend_implementation = get_document(BACKEND_IMPLEMENTATION_DOCUMENT_ID)
    frontend_implementation = get_document(FRONTEND_IMPLEMENTATION_DOCUMENT_ID)
    backend_implementation_status = get_document_status(backend_implementation)
    frontend_implementation_status = get_document_status(frontend_implementation)
    backend_code_artifact = get_file_status(BACKEND_CODE_ARTIFACT_PATH)
    frontend_code_artifact = get_file_status(FRONTEND_CODE_ARTIFACT_PATH)
    next_num = fetch_next_task_number()

    created_task_ids: list[str] = []

    if not api_contract_status["backend_ready"]:
        if not api_contract_status["exists"]:
            api_contract = ensure_api_contract_document("codex-supervisor")
            api_contract_status = get_api_contract_status(api_contract)
        backend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=backend_task_id,
            project_name=PRIMARY_PROJECT_NAME,
            title=BACKEND_CONTRACT_TASK_TITLE,
            description=embed_route_in_description(
                "Create backend section in shared api-contract for message polling and task reporting.",
                BACKEND_CONTRACT_ROUTE,
            ),
            task_type=db_task_type_for_route(BACKEND_CONTRACT_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="codex-backend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(backend_task_id)
        next_num += 1

    if not api_contract_status["frontend_ready"]:
        frontend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=frontend_task_id,
            project_name=PRIMARY_PROJECT_NAME,
            title=FRONTEND_CONTRACT_TASK_TITLE,
            description=embed_route_in_description(
                "Review and update frontend section in shared api-contract for polling/task update flows.",
                FRONTEND_STRUCTURED_CONTRACT_ROUTE,
            ),
            task_type=db_task_type_for_route(FRONTEND_STRUCTURED_CONTRACT_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="gemini-frontend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(frontend_task_id)
        next_num += 1

    if created_task_ids:
        print(f"Created tasks: {', '.join(created_task_ids)}")
        return

    if not backend_implementation_status["exists"] or not backend_code_artifact["exists"]:
        backend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=backend_task_id,
            project_name=PRIMARY_PROJECT_NAME,
            title=BACKEND_IMPLEMENTATION_TASK_TITLE,
            description=embed_route_in_description(
                "Implement backend endpoints using the finalized shared api-contract.",
                BACKEND_IMPLEMENTATION_ROUTE,
            ),
            task_type=db_task_type_for_route(BACKEND_IMPLEMENTATION_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="codex-backend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(backend_task_id)
        next_num += 1

    if not frontend_implementation_status["exists"] or not frontend_code_artifact["exists"]:
        frontend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=frontend_task_id,
            project_name=PRIMARY_PROJECT_NAME,
            title=FRONTEND_IMPLEMENTATION_TASK_TITLE,
            description=embed_route_in_description(
                "Implement frontend client behavior against the finalized shared api-contract.",
                FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
            ),
            task_type=db_task_type_for_route(FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="gemini-frontend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(frontend_task_id)

    if created_task_ids:
        print(f"Created tasks: {', '.join(created_task_ids)}")
    else:
        print("No new tasks seeded. Shared API contract and follow-up tasks are already in place.")

def run_supervisor() -> None:
    agent_id = "codex-supervisor"
    agent = get_agent_by_agent_id(agent_id)
    if not agent:
        raise RuntimeError("Supervisor agent not found.")

    print(f"=== Agent boot: {agent_id} ===")

    resume = get_startup_resume(agent_id)
    if resume:
        print("\n--- STARTUP RESUME ---")
        print(resume["content"])
        print("----------------------\n")

    current_tasks = fetch_all_tasks(limit=100, project_name=PRIMARY_PROJECT_NAME)
    repair_api_contract_document(current_tasks, agent_id)

    pending_updates = fetch_supervisor_updates_for_project(PRIMARY_PROJECT_NAME, limit=20)
    print(f"Pending supervisor updates: {len(pending_updates)}")

    for msg in pending_updates:
        print(f"Reviewing {msg['message_id']} from {msg.get('from_agent')}")
        maybe_create_agentic_followup(msg, current_tasks)
        mark_message_processed(msg["message_id"])

    # 先收尾，再决定是否派新任务
    maybe_seed_tasks(len(pending_updates))

    # 重新读取任务状态，确保 summary 是最新的
    tasks = fetch_all_tasks(limit=50, project_name=PRIMARY_PROJECT_NAME)
    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    backend_implementation = get_document(BACKEND_IMPLEMENTATION_DOCUMENT_ID)
    frontend_implementation = get_document(FRONTEND_IMPLEMENTATION_DOCUMENT_ID)
    integration_review = maybe_refresh_integration_review_package(
        tasks,
        api_contract,
        backend_implementation,
        frontend_implementation,
    )
    if not integration_review:
        integration_review = get_document(INTEGRATION_REVIEW_DOCUMENT_ID)
    summary_content = build_sync_summary(
        pending_updates,
        tasks,
        api_contract,
        backend_implementation,
        frontend_implementation,
        integration_review,
    )

    update_document_with_lock(
        document_id="project-sync-summary",
        project_name=PRIMARY_PROJECT_NAME,
        title="Project Sync Summary",
        document_type="sync_summary",
        storage_type="db",
        source_agent_id=agent_id,
        build_content=lambda _current: summary_content,
    )

    print("Supervisor summary updated.")


if __name__ == "__main__":
    run_supervisor()
