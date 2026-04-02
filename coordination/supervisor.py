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


def build_sync_summary(messages: list[dict], tasks: list[dict], api_contract: dict | None) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    api_contract_status = get_api_contract_status(api_contract)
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
        lines.extend(
            [
                f"### {API_CONTRACT_DOCUMENT_ID}",
                f"- Version: {api_contract_status['version']}",
                f"- Updated by: {api_contract_status['source_agent']}",
                f"- Backend section: {'ready' if api_contract_status['backend_ready'] else 'pending'}",
                f"- Frontend section: {'ready' if api_contract_status['frontend_ready'] else 'pending'}",
                (
                    "- Next seeding gate: implementation tasks allowed"
                    if api_contract_status["backend_ready"] and api_contract_status["frontend_ready"]
                    else "- Next seeding gate: wait for both backend/frontend contract updates"
                ),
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

    tasks = fetch_all_tasks(limit=200)
    existing_titles = {task["title"] for task in tasks}
    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    api_contract_status = get_api_contract_status(api_contract)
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

    if BACKEND_IMPLEMENTATION_TASK_TITLE not in existing_titles:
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

    if FRONTEND_IMPLEMENTATION_TASK_TITLE not in existing_titles:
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
    summary_content = build_sync_summary(pending_updates, tasks, api_contract)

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
