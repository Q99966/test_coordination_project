from __future__ import annotations

from datetime import datetime
import sys
import uuid

from db import (
    fetch_todo_tasks,
    get_agent_by_agent_id,
    get_startup_resume,
    insert_reply_message,
    mark_task_doing,
    mark_task_done,
)


def generate_message_id() -> str:
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:6]
    return f"msg-{now}-{short}"


def handle_task(agent_id: str, task: dict) -> tuple[str, str]:
    title = task["title"]
    description = task.get("description") or ""
    task_id = task["task_id"]

    reply_title = f"Task completed: {title}"
    reply_content = (
        f"[{agent_id}] completed assigned task.\n\n"
        f"Task ID: {task_id}\n"
        f"Title: {title}\n"
        f"Description: {description}\n\n"
        "Status: done\n"
        "Next step: supervisor review."
    )
    return reply_title, reply_content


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

    tasks = fetch_todo_tasks(agent_id, limit=10)
    print(f"Pending tasks: {len(tasks)}")

    for task in tasks:
        print(f"Processing {task['task_id']} | {task['title']}")
        mark_task_doing(task["task_id"])

        reply_title, reply_content = handle_task(agent_id, task)
        mark_task_done(task["task_id"], reply_content)

        insert_reply_message(
            message_id=generate_message_id(),
            from_agent_id=agent_id,
            to_agent_id="codex-supervisor",
            message_type="task_update",
            title=reply_title,
            content=reply_content,
            correlation_id=task["task_id"],
            related_document_id=task.get("related_document_id"),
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