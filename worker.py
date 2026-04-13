from __future__ import annotations

import argparse
from datetime import datetime
import sys
import uuid

from coordination_core.constants import (
    API_CONTRACT_DOCUMENT_ID,
    BACKEND_IMPLEMENTATION_DOCUMENT_ID,
    FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
    PRIMARY_PROJECT_NAME,
)
from coordination_core.contracts import (
    extract_contract_block,
    has_contract_content,
    update_shared_api_contract,
)
from coordination_core.implementations import (
    backend_code_artifact_path_for_task,
    build_backend_code_artifact,
    build_backend_implementation_document,
    build_frontend_code_artifact,
    build_frontend_implementation_document,
    frontend_code_artifact_path_for_task,
    write_generated_artifact,
)
from coordination_core.task_intents import (
    is_api_contract_task,
    is_backend_implementation_task,
    is_frontend_implementation_task,
)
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


def generate_message_id() -> str:
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:6]
    return f"msg-{now}-{short}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run one backend/frontend worker pass for a specific project."
    )
    parser.add_argument("agent_id", help="Agent id such as codex-backend or gemini-frontend.")
    parser.add_argument("--project-name", default=PRIMARY_PROJECT_NAME)
    return parser.parse_args()


def write_document(
    *,
    document_id: str,
    title: str,
    document_type: str,
    content: str,
    source_agent_id: str,
    project_name: str,
) -> str:
    # Keep the worker-facing helper small so task handlers only need to decide
    # "what to write", not "how locking/upsert works".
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
    # Implementation tasks are gated behind a complete shared contract. This
    # keeps backend/frontend generators from drifting away from the agreed API.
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
            project_name=task.get("project_name") or PRIMARY_PROJECT_NAME,
        )
        contribution = "backend implementation plan"
    else:
        artifact_path = write_generated_artifact(
            frontend_code_artifact_path_for_task(task),
            build_frontend_code_artifact(task, api_contract),
        )
        related_document_id = write_document(
            document_id=FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
            title="Frontend Implementation Plan",
            document_type="design",
            content=build_frontend_implementation_document(task, api_contract),
            source_agent_id=agent_id,
            project_name=task.get("project_name") or PRIMARY_PROJECT_NAME,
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

    # Route-specific handlers live in coordination_core. The entry worker only
    # decides which branch applies for the assigned task.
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


def run_worker(agent_id: str, project_name: str) -> None:
    agent = get_agent_by_agent_id(agent_id)
    if not agent:
        raise RuntimeError(f"Agent not found: {agent_id}")

    print(f"=== Agent boot: {agent['agent_id']} ===")

    resume = get_startup_resume(agent_id)
    if resume:
        print("\n--- STARTUP RESUME ---")
        print(resume["content"])
        print("----------------------\n")

    tasks = fetch_todo_tasks(agent_id, limit=10, project_name=project_name)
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
    args = parse_args()
    run_worker(args.agent_id, args.project_name)
