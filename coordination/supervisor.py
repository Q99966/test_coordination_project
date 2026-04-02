from __future__ import annotations

from datetime import datetime

from db import (
    count_open_tasks,
    create_task,
    fetch_all_tasks,
    fetch_next_task_number,
    fetch_supervisor_updates,
    get_agent_by_agent_id,
    get_startup_resume,
    mark_message_processed,
    upsert_document,
)


def build_sync_summary(messages: list[dict], tasks: list[dict]) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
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

    next_num = fetch_next_task_number()

    backend_task_id = f"task-{next_num:06d}"
    frontend_task_id = f"task-{next_num + 1:06d}"

    create_task(
        task_id=backend_task_id,
        project_name="voice-assistant",
        title="Implement backend API contract draft",
        description="Create initial backend API contract for message polling and task reporting.",
        task_type="backend",
        priority=3,
        creator_agent_id="codex-supervisor",
        assignee_agent_id="codex-backend",
        reviewer_agent_id="codex-supervisor",
        related_document_id="codex-backend-startup-resume",
    )

    create_task(
        task_id=frontend_task_id,
        project_name="voice-assistant",
        title="Implement frontend API contract draft review",
        description="Review frontend expectations for polling/task update API and prepare client-side notes.",
        task_type="frontend",
        priority=3,
        creator_agent_id="codex-supervisor",
        assignee_agent_id="gemini-frontend",
        reviewer_agent_id="codex-supervisor",
        related_document_id="gemini-frontend-startup-resume",
    )

    print(f"Created tasks: {backend_task_id}, {frontend_task_id}")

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
    summary_content = build_sync_summary(pending_updates, tasks)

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