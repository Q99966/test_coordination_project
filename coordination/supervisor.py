from __future__ import annotations

from datetime import datetime

from db import (
    fetch_all_tasks,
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
    tasks = fetch_all_tasks(limit=50)

    print(f"Pending supervisor updates: {len(pending_updates)}")

    if not pending_updates:
        upsert_document(
            document_id="project-sync-summary",
            project_name="voice-assistant",
            title="Project Sync Summary",
            document_type="sync_summary",
            storage_type="db",
            content=build_sync_summary([], tasks),
            source_agent_id=agent_id,
        )
        print("No new supervisor updates. Summary document refreshed.")
        return

    for msg in pending_updates:
        print(f"Reviewing {msg['message_id']} from {msg.get('from_agent')}")
        mark_message_processed(msg["message_id"])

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