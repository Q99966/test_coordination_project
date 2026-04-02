from __future__ import annotations

from datetime import datetime
import re

from db import (
    count_open_tasks,
    create_task,
    fetch_all_tasks,
    fetch_next_task_number,
    fetch_supervisor_updates,
    get_agent_by_agent_id,
    get_document,
    get_startup_resume,
    mark_message_processed,
    upsert_document,
)

API_CONTRACT_DOCUMENT_ID = "api-contract"
BACKEND_IMPLEMENTATION_DOCUMENT_ID = "backend-implementation-plan"
FRONTEND_IMPLEMENTATION_DOCUMENT_ID = "frontend-implementation-plan"
INTEGRATION_REVIEW_DOCUMENT_ID = "integration-review-package"
BACKEND_CONTRACT_TASK_TITLE = "Implement backend API contract draft"
FRONTEND_CONTRACT_TASK_TITLE = "Implement frontend API contract draft review"
BACKEND_IMPLEMENTATION_TASK_TITLE = "Implement backend endpoints from shared API contract"
FRONTEND_IMPLEMENTATION_TASK_TITLE = "Implement frontend client from shared API contract"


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
        }

    content = document.get("content") or ""
    backend_block = extract_contract_block(content, "backend")
    frontend_block = extract_contract_block(content, "frontend")
    return {
        "exists": True,
        "version": document.get("version"),
        "updated_at": document.get("updated_at"),
        "source_agent": document.get("source_agent"),
        "backend_ready": has_contract_content(backend_block),
        "frontend_ready": has_contract_content(frontend_block),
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
    acceptance_ready = len(open_relevant_tasks) == 0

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

    lines.extend(["", "## Recommended Next Actions", ""])
    if acceptance_ready:
        lines.extend(
            [
                "- Start real endpoint and client implementation against the accepted contract and plans.",
                "- Keep future changes synchronized by revising `api-contract` before changing request/response fields.",
                "- Use this package as the handoff document for code delivery and verification.",
            ]
        )
    else:
        lines.extend(
            [
                "- Resolve remaining open or blocked tasks before delivery handoff.",
                "- Refresh implementation plans after any API contract changes.",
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
                f"- [{task['status']}] {task['task_id']} | {task['title']} | assignee={task.get('assignee_agent')}"
            )

    lines.extend(["", "## Shared Documents", ""])

    if not api_contract_status["exists"]:
        lines.append("- api-contract: not created yet")
    else:
        if not (api_contract_status["backend_ready"] and api_contract_status["frontend_ready"]):
            next_gate_line = "- Next seeding gate: wait for both backend/frontend contract updates"
        elif backend_implementation_status["exists"] and frontend_implementation_status["exists"]:
            next_gate_line = "- Next seeding gate: implementation artifacts already ready"
        else:
            next_gate_line = "- Next seeding gate: implementation tasks allowed"

        lines.extend(
            [
                f"### {API_CONTRACT_DOCUMENT_ID}",
                f"- Version: {api_contract_status['version']}",
                f"- Updated by: {api_contract_status['source_agent']}",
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

    open_task_count = count_open_tasks()
    if open_task_count > 0:
        print(f"Open tasks already exist: {open_task_count}")
        return

    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    api_contract_status = get_api_contract_status(api_contract)
    backend_implementation = get_document(BACKEND_IMPLEMENTATION_DOCUMENT_ID)
    frontend_implementation = get_document(FRONTEND_IMPLEMENTATION_DOCUMENT_ID)
    backend_implementation_status = get_document_status(backend_implementation)
    frontend_implementation_status = get_document_status(frontend_implementation)
    next_num = fetch_next_task_number()

    created_task_ids: list[str] = []

    if not api_contract_status["backend_ready"]:
        if not api_contract_status["exists"]:
            api_contract = ensure_api_contract_document("codex-supervisor")
            api_contract_status = get_api_contract_status(api_contract)
        backend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=backend_task_id,
            project_name="voice-assistant",
            title=BACKEND_CONTRACT_TASK_TITLE,
            description="Create backend section in shared api-contract for message polling and task reporting.",
            task_type="backend",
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
            project_name="voice-assistant",
            title=FRONTEND_CONTRACT_TASK_TITLE,
            description="Review and update frontend section in shared api-contract for polling/task update flows.",
            task_type="frontend",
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

    if not backend_implementation_status["exists"]:
        backend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=backend_task_id,
            project_name="voice-assistant",
            title=BACKEND_IMPLEMENTATION_TASK_TITLE,
            description="Implement backend endpoints using the finalized shared api-contract.",
            task_type="backend",
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="codex-backend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(backend_task_id)
        next_num += 1

    if not frontend_implementation_status["exists"]:
        frontend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=frontend_task_id,
            project_name="voice-assistant",
            title=FRONTEND_IMPLEMENTATION_TASK_TITLE,
            description="Implement frontend client behavior against the finalized shared api-contract.",
            task_type="frontend",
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

    pending_updates = fetch_supervisor_updates(limit=20)
    print(f"Pending supervisor updates: {len(pending_updates)}")

    for msg in pending_updates:
        print(f"Reviewing {msg['message_id']} from {msg.get('from_agent')}")
        mark_message_processed(msg["message_id"])

    # 先收尾，再决定是否派新任务
    maybe_seed_tasks(len(pending_updates))

    # 重新读取任务状态，确保 summary 是最新的
    tasks = fetch_all_tasks(limit=50)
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

    upsert_document(
        document_id="project-sync-summary",
        project_name="voice-assistant",
        title="Project Sync Summary",
        document_type="sync_summary",
        storage_type="db",
        content=summary_content,
        source_agent_id=agent_id,
    )

    print("Supervisor summary updated.")


if __name__ == "__main__":
    run_supervisor()
