from __future__ import annotations

import argparse
from pathlib import Path

from db import fetch_all_tasks, update_task_status
from seed_simple_fullstack_test import TASK_SPECS
from task_routing import FRONTEND_AGENTIC_ROUTE, detect_route, extract_source_task_id, is_agentic_followup_task


DEFAULT_PROJECT_NAME = "voice-assistant"
PROJECT_ROOT = Path(__file__).resolve().parent
AGENTIC_PROPOSAL_ROOT = PROJECT_ROOT / "generated" / "agentic" / "proposals"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reset the controlled simple fullstack workflow test so it can be rerun."
    )
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument(
        "--mode",
        choices=("full", "agentic"),
        default="full",
        help="full: rerun backend + structured + agentic follow-ups; agentic: rerun follow-up proposals only.",
    )
    parser.add_argument(
        "--keep-proposals",
        action="store_true",
        help="Do not delete generated/agentic/proposals artifacts.",
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def simple_fullstack_titles() -> set[str]:
    return {spec["title"] for spec in TASK_SPECS}


def simple_fullstack_followup_titles() -> set[str]:
    return {
        f"{spec['title']} [agentic follow-up]"
        for spec in TASK_SPECS
        if spec["route"] == FRONTEND_AGENTIC_ROUTE
    }


def is_simple_fullstack_task(task: dict) -> bool:
    title = task.get("title") or ""
    if title in simple_fullstack_titles():
        return True
    if title in simple_fullstack_followup_titles():
        return True
    return False


def remove_agentic_proposals(dry_run: bool) -> list[str]:
    if not AGENTIC_PROPOSAL_ROOT.exists():
        return []
    removed: list[str] = []
    for path in sorted(AGENTIC_PROPOSAL_ROOT.rglob("*"), reverse=True):
        if path.is_file():
            removed.append(str(path.relative_to(PROJECT_ROOT)))
            if not dry_run:
                path.unlink()
    for path in sorted(AGENTIC_PROPOSAL_ROOT.rglob("*"), reverse=True):
        if path.is_dir():
            try:
                if not dry_run:
                    path.rmdir()
            except OSError:
                pass
    return removed


def followup_source_ids(tasks: list[dict]) -> set[str]:
    source_ids: set[str] = set()
    for task in tasks:
        if not is_agentic_followup_task(task):
            continue
        source_id = extract_source_task_id(task)
        if source_id:
            source_ids.add(source_id)
    return source_ids


def desired_status(task: dict, mode: str, existing_followup_source_ids: set[str]) -> tuple[str, str]:
    title = task.get("title") or ""
    route = detect_route(task)
    is_followup = "[agentic follow-up]" in title
    has_followup = task.get("task_id") in existing_followup_source_ids

    if mode == "agentic":
        if route == FRONTEND_AGENTIC_ROUTE and is_followup:
            return "todo", "reset simple fullstack agentic follow-up for rerun"
        if route == FRONTEND_AGENTIC_ROUTE:
            if has_followup:
                return "blocked", "keep source task blocked while rerunning simple fullstack agentic follow-up"
            return task.get("status") or "todo", "left unchanged"
        return task.get("status") or "todo", "left unchanged"

    if route == FRONTEND_AGENTIC_ROUTE and is_followup:
        return "todo", "reset simple fullstack agentic follow-up for rerun"
    if route == FRONTEND_AGENTIC_ROUTE:
        if has_followup:
            return "blocked", "keep source task blocked because follow-up lane already exists"
        return "todo", "reset simple fullstack agentic source task for rerun"
    return "todo", "reset simple fullstack structured/backend task for rerun"


def main() -> None:
    args = parse_args()
    tasks = [task for task in fetch_all_tasks(limit=300, project_name=args.project_name) if is_simple_fullstack_task(task)]
    existing_followup_source_ids = followup_source_ids(tasks)

    if not tasks:
        print("No simple fullstack test tasks found.")
        return

    changed = 0
    for task in tasks:
        status, summary = desired_status(task, args.mode, existing_followup_source_ids)
        current_status = task.get("status")
        if args.mode == "agentic" and detect_route(task) != FRONTEND_AGENTIC_ROUTE:
            continue
        if current_status == status:
            print(f"Unchanged: {task['task_id']} | {current_status} | {task['title']}")
            continue
        print(f"Reset: {task['task_id']} | {current_status} -> {status} | {task['title']}")
        if not args.dry_run:
            update_task_status(task["task_id"], status, summary)
        changed += 1

    removed = [] if args.keep_proposals else remove_agentic_proposals(args.dry_run)
    if removed:
        print("Proposal artifacts cleared:")
        for path in removed:
            print(f"  - {path}")

    if args.dry_run:
        print(f"Dry run only. Would update {changed} task(s).")
    else:
        print(f"Updated {changed} task(s).")


if __name__ == "__main__":
    main()
