from __future__ import annotations

import argparse
import os
import platform
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db import (
    fetch_all_tasks,
    fetch_supervisor_updates_for_project,
    get_document,
)


PROJECT_ROOT = Path(__file__).resolve().parent
OPS_DIR = PROJECT_ROOT / "runtime" / "ops"
PROPOSALS_DIR = PROJECT_ROOT / "generated" / "agentic" / "proposals"


@dataclass(frozen=True)
class ProcessSpec:
    label: str
    pid_file: str
    scope: str


PROCESS_SPECS = (
    ProcessSpec("supervisor loop", "supervisor.pid", "wsl"),
    ProcessSpec("backend worker loop", "backend_worker.pid", "wsl"),
    ProcessSpec("windows structured worker", "windows_structured.pid", "windows"),
    ProcessSpec("windows agentic worker", "windows_agentic.pid", "windows"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check stack health across supervisor, workers, proposals, and stale tasks."
    )
    parser.add_argument("--project-name", default="voice-assistant")
    parser.add_argument(
        "--stale-minutes",
        type=int,
        default=30,
        help="Warn when a doing task has been stale for at least this many minutes.",
    )
    parser.add_argument(
        "--scope",
        choices=("auto", "wsl", "windows", "all"),
        default="auto",
        help=(
            "Which pid-file scope to validate as local processes. "
            "auto validates the current platform and treats the other side as informational."
        ),
    )
    parser.add_argument(
        "--require-processes",
        action="store_true",
        help="Treat missing or dead local-scope pid files as hard failures.",
    )
    return parser.parse_args()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def current_scope() -> str:
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    return "wsl"


def should_validate_process(spec_scope: str, requested_scope: str) -> bool:
    if requested_scope == "all":
        return True
    if requested_scope == "auto":
        return spec_scope == current_scope()
    return spec_scope == requested_scope


def process_is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def task_age_minutes(task: dict) -> float:
    updated_at = task.get("updated_at")
    if updated_at is None:
        return 0.0
    return (utc_now() - updated_at).total_seconds() / 60.0


def print_result(level: str, message: str) -> None:
    print(f"{level} | {message}")


def check_processes(args: argparse.Namespace) -> list[str]:
    failures: list[str] = []
    if not OPS_DIR.exists():
        print_result("WARN", f"ops directory missing: {OPS_DIR}")
        if args.require_processes:
            return [f"ops directory missing: {OPS_DIR}"]
        return failures

    for spec in PROCESS_SPECS:
        pid_path = OPS_DIR / spec.pid_file
        validate = should_validate_process(spec.scope, args.scope)
        if not pid_path.exists():
            level = "FAIL" if validate and args.require_processes else ("WARN" if validate else "INFO")
            print_result(level, f"{spec.label}: pid file missing ({pid_path.relative_to(PROJECT_ROOT)})")
            if validate and args.require_processes:
                failures.append(f"{spec.label} pid file missing")
            continue

        raw_pid = pid_path.read_text(encoding="utf-8").strip()
        if not raw_pid.isdigit():
            level = "FAIL" if validate and args.require_processes else "WARN"
            print_result(level, f"{spec.label}: invalid pid file content: {raw_pid!r}")
            if validate and args.require_processes:
                failures.append(f"{spec.label} pid invalid")
            continue

        pid = int(raw_pid)
        if validate:
            if process_is_running(pid):
                print_result("PASS", f"{spec.label}: pid {pid} is running")
            else:
                level = "FAIL" if args.require_processes else "WARN"
                print_result(level, f"{spec.label}: pid {pid} is not running")
                if args.require_processes:
                    failures.append(f"{spec.label} pid {pid} not running")
        else:
            print_result(
                "INFO",
                f"{spec.label}: pid file present with pid {pid} (not validated from this platform)",
            )

    return failures


def check_summary(project_name: str) -> list[str]:
    failures: list[str] = []
    summary = get_document("project-sync-summary")
    if not summary:
        print_result("FAIL", "project-sync-summary document missing")
        return ["missing project-sync-summary"]

    updated_at = summary.get("updated_at")
    if updated_at is None:
        print_result("WARN", "project-sync-summary has no updated_at")
    else:
        age_minutes = (utc_now() - updated_at).total_seconds() / 60.0
        if age_minutes <= 30:
            print_result("PASS", f"project-sync-summary exists and is fresh ({age_minutes:.1f}m old)")
        else:
            print_result("WARN", f"project-sync-summary exists but is stale ({age_minutes:.1f}m old)")

    content = summary.get("content", "")
    if "## Frontend Execution Lanes" in content:
        print_result("PASS", "summary includes frontend lane section")
    else:
        print_result("FAIL", "summary missing frontend lane section")
        failures.append("summary missing frontend lane section")

    if "## Agentic Proposals" in content:
        print_result("PASS", "summary includes agentic proposals section")
    else:
        print_result("FAIL", "summary missing agentic proposals section")
        failures.append("summary missing agentic proposals section")

    pending_updates = fetch_supervisor_updates_for_project(project_name, limit=100)
    if pending_updates:
        print_result("WARN", f"pending supervisor updates: {len(pending_updates)}")
    else:
        print_result("PASS", "pending supervisor updates: 0")

    return failures


def check_tasks(project_name: str, stale_minutes: int) -> list[str]:
    failures: list[str] = []
    tasks = fetch_all_tasks(limit=500, project_name=project_name)
    doing_tasks = [task for task in tasks if task.get("status") == "doing"]
    stale_threshold = timedelta(minutes=stale_minutes)
    stale_tasks = [
        task for task in doing_tasks if task.get("updated_at") and utc_now() - task["updated_at"] >= stale_threshold
    ]

    if not doing_tasks:
        print_result("PASS", "no tasks currently in doing state")
    else:
        print_result("INFO", f"tasks currently in doing state: {len(doing_tasks)}")

    if stale_tasks:
        print_result("WARN", f"stale doing tasks >= {stale_minutes}m: {len(stale_tasks)}")
        for task in stale_tasks[:10]:
            print_result(
                "INFO",
                f"stale task {task['task_id']} | assignee={task.get('assignee_agent')} | "
                f"age={task_age_minutes(task):.1f}m | {task['title']}",
            )
    else:
        print_result("PASS", f"no stale doing tasks >= {stale_minutes}m")

    open_tasks = [task for task in tasks if task.get("status") in {"todo", "doing", "blocked", "review"}]
    print_result("INFO", f"open tasks in project {project_name}: {len(open_tasks)}")
    return failures


def check_proposals() -> list[str]:
    failures: list[str] = []
    if not PROPOSALS_DIR.exists():
        print_result("INFO", "proposal directory missing; pending proposal artifacts: 0")
        return failures

    proposal_files = sorted(path for path in PROPOSALS_DIR.rglob("*") if path.is_file())
    if not proposal_files:
        print_result("PASS", "pending proposal artifacts: 0")
        return failures

    print_result("INFO", f"pending proposal artifacts: {len(proposal_files)}")
    for path in proposal_files[:10]:
        print_result("INFO", f"proposal: {path.relative_to(PROJECT_ROOT)}")
    return failures


def main() -> None:
    args = parse_args()
    failures: list[str] = []
    failures.extend(check_processes(args))
    failures.extend(check_summary(args.project_name))
    failures.extend(check_tasks(args.project_name, args.stale_minutes))
    failures.extend(check_proposals())

    if failures:
        print_result("FAIL", f"stack health check completed with {len(failures)} hard failure(s)")
        raise SystemExit(1)

    print_result("PASS", "stack health check completed without hard failures")


if __name__ == "__main__":
    main()
