from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db import fetch_all_tasks, update_task_status
from task_routing import detect_route


PROJECT_ROOT = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Recover tasks that were left in doing state after an interrupted worker run."
    )
    parser.add_argument("--project-name", default="voice-assistant")
    parser.add_argument("--agent-id", help="Optional assignee agent filter, such as gemini-frontend.")
    parser.add_argument(
        "--stale-minutes",
        type=int,
        default=10,
        help="Only recover tasks whose updated_at is older than this many minutes.",
    )
    parser.add_argument(
        "--task-id",
        action="append",
        default=[],
        help="Recover a specific task_id immediately. May be passed multiple times.",
    )
    parser.add_argument(
        "--reset-status",
        choices=("todo", "blocked"),
        default="todo",
        help="Status to apply during recovery.",
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def task_age_minutes(task: dict) -> float:
    updated_at = task.get("updated_at")
    if updated_at is None:
        return 0.0
    return (utc_now() - updated_at).total_seconds() / 60.0


def runtime_dir_for_task(task: dict) -> Path | None:
    task_id = task["task_id"]
    assignee = task.get("assignee_agent")
    route = detect_route(task)
    if assignee == "gemini-frontend" and route == "frontend_agentic":
        return PROJECT_ROOT / "runtime" / "gemini_agentic_worker" / task_id
    if assignee == "gemini-frontend":
        return PROJECT_ROOT / "runtime" / "gemini_worker" / task_id
    return None


def is_recovery_candidate(task: dict, args: argparse.Namespace) -> bool:
    if task.get("status") != "doing":
        return False
    if args.agent_id and task.get("assignee_agent") != args.agent_id:
        return False
    if args.task_id:
        return task.get("task_id") in set(args.task_id)

    threshold = timedelta(minutes=args.stale_minutes)
    updated_at = task.get("updated_at")
    if updated_at is None:
        return False
    return utc_now() - updated_at >= threshold


def describe_task(task: dict) -> str:
    route = detect_route(task) or "legacy"
    age = f"{task_age_minutes(task):.1f}m"
    runtime_dir = runtime_dir_for_task(task)
    if runtime_dir is None:
        runtime_state = "runtime=n/a"
    else:
        stdout_exists = (runtime_dir / "stdout.txt").exists()
        stderr_exists = (runtime_dir / "stderr.txt").exists()
        runtime_state = (
            f"runtime={runtime_dir.relative_to(PROJECT_ROOT)} "
            f"stdout={'yes' if stdout_exists else 'no'} "
            f"stderr={'yes' if stderr_exists else 'no'}"
        )
    return (
        f"{task['task_id']} | assignee={task.get('assignee_agent')} | route={route} | "
        f"status={task.get('status')} | age={age} | {runtime_state} | {task['title']}"
    )


def main() -> None:
    args = parse_args()
    tasks = fetch_all_tasks(limit=500, project_name=args.project_name)
    candidates = [task for task in tasks if is_recovery_candidate(task, args)]

    if not candidates:
        print("No interrupted tasks matched the recovery criteria.")
        return

    for task in candidates:
        print(describe_task(task))

    if args.dry_run:
        print(f"Dry run only. Would recover {len(candidates)} task(s).")
        return

    for task in candidates:
        summary = (
            f"Recovered from interrupted worker run. Previous state was doing; reset to {args.reset_status} "
            f"by recover_interrupted_tasks.py."
        )
        update_task_status(task["task_id"], args.reset_status, summary)

    print(f"Recovered {len(candidates)} task(s) to {args.reset_status}.")


if __name__ == "__main__":
    main()
