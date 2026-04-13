from __future__ import annotations

import argparse
from pathlib import Path
import re

from db import fetch_all_tasks, fetch_recent_task_updates, get_document


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_PROJECT_NAME = "voice-assistant"
REQUIRED_TASK_TITLES = [
    "Draft notes app backend API contract",
    "Review notes app API contract from frontend perspective",
    "Implement simple notes API backend",
    "Propose notes app HTML file only",
    "Propose notes app CSS file only",
    "Propose notes app JS file only",
]
FOLLOWUP_TITLES = [
    "Propose notes app HTML file only [agentic follow-up]",
    "Propose notes app CSS file only [agentic follow-up]",
    "Propose notes app JS file only [agentic follow-up]",
]
AGENTIC_SOURCE_TITLES = [
    "Propose notes app HTML file only",
    "Propose notes app CSS file only",
    "Propose notes app JS file only",
]
DEFAULT_PROPOSAL_PATHS = [
    "generated/agentic/proposals/frontend/index.html",
    "generated/agentic/proposals/frontend/styles/app.css",
    "generated/agentic/proposals/frontend/js/app.js",
]
DEFAULT_BACKEND_ARTIFACT_PATHS = [
    "generated/notes_backend.py",
]
DEFAULT_PROMOTED_PATHS = [
    "frontend/index.html",
    "frontend/styles/app.css",
    "frontend/js/app.js",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check the controlled simple fullstack workflow test status."
    )
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument(
        "--require-promoted-files",
        action="store_true",
        help="Fail unless the expected promoted frontend files exist.",
    )
    return parser.parse_args()


def get_task_map(project_name: str) -> dict[str, dict]:
    tasks = fetch_all_tasks(limit=300, project_name=project_name)
    return {task["title"]: task for task in tasks}


def check(condition: bool, label: str) -> tuple[bool, str]:
    return condition, f"{'PASS' if condition else 'FAIL'} | {label}"


def proposal_paths_from_updates(project_name: str) -> set[str]:
    paths: set[str] = set()
    rows = fetch_recent_task_updates(project_name, limit=100)
    pattern = re.compile(r"Code artifact written:\s+(.+)")
    for row in rows:
        title = row.get("title") or ""
        content = row.get("content") or ""
        if "gemini agentic worker" not in content.lower():
            continue
        match = pattern.search(content)
        if not match:
            continue
        raw_path = match.group(1).strip()
        normalized = raw_path.replace("\\", "/")
        marker = "/generated/agentic/proposals/"
        if marker in normalized:
            _, tail = normalized.split(marker, 1)
            paths.add(f"generated/agentic/proposals/{tail}")
    return paths


def main() -> None:
    args = parse_args()
    task_map = get_task_map(args.project_name)
    summary = get_document("project-sync-summary")
    api_contract = get_document("api-contract")
    update_proposal_paths = proposal_paths_from_updates(args.project_name)

    results: list[tuple[bool, str]] = []

    for title in REQUIRED_TASK_TITLES:
        task = task_map.get(title)
        results.append(check(task is not None, f"task exists: {title}"))

    backend_contract_task = task_map.get("Draft notes app backend API contract")
    if backend_contract_task:
        results.append(
            check(
                backend_contract_task.get("status") in {"done", "blocked", "review", "todo", "doing"},
                "backend contract task has a valid workflow status",
            )
        )

    backend_task = task_map.get("Implement simple notes API backend")
    if backend_task:
        results.append(
            check(
                backend_task.get("status") in {"done", "blocked", "review", "todo", "doing"},
                "backend task has a valid workflow status",
            )
        )

    structured_task = task_map.get("Review notes app API contract from frontend perspective")
    if structured_task:
        results.append(
            check(
                structured_task.get("status") in {"done", "blocked", "review", "todo", "doing"},
                "structured frontend review task has a valid workflow status",
            )
        )

    followup_count = 0
    for title in FOLLOWUP_TITLES:
        task = task_map.get(title)
        if task:
            followup_count += 1
    done_source_count = 0
    for title in AGENTIC_SOURCE_TITLES:
        task = task_map.get(title)
        if task and task.get("status") == "done":
            done_source_count += 1
    results.append(
        check(
            followup_count >= 1 or done_source_count >= 1,
            "at least one agentic follow-up exists or direct agentic source tasks completed",
        )
    )

    proposal_hits = 0
    for relative_path in DEFAULT_PROPOSAL_PATHS:
        if (PROJECT_ROOT / relative_path).exists() or relative_path in update_proposal_paths:
            proposal_hits += 1
    results.append(check(proposal_hits >= 1, "at least one agentic proposal artifact exists"))

    backend_artifact_hits = 0
    for relative_path in DEFAULT_BACKEND_ARTIFACT_PATHS:
        if (PROJECT_ROOT / relative_path).exists():
            backend_artifact_hits += 1
    results.append(
        check(
            backend_artifact_hits >= 1 or (backend_task and backend_task.get("status") == "blocked"),
            "backend artifact exists or backend task is explicitly gated",
        )
    )

    results.append(check(summary is not None, "project-sync-summary exists"))
    if summary:
        content = summary.get("content") or ""
        results.append(check("## Frontend Execution Lanes" in content, "summary includes frontend lane section"))
        results.append(check("## Agentic Proposals" in content, "summary includes agentic proposals section"))

    results.append(check(api_contract is not None, "api-contract exists"))
    if api_contract:
        api_content = api_contract.get("content") or ""
        results.append(check(api_contract.get("title") == "Shared API Contract", "api-contract title is intact"))
        results.append(check("## Backend Draft" in api_content, "api-contract still has backend draft section"))
        results.append(check("## Frontend Review" in api_content, "api-contract still has frontend review section"))

    if args.require_promoted_files:
        for relative_path in DEFAULT_PROMOTED_PATHS:
            results.append(
                check(
                    (PROJECT_ROOT / relative_path).exists(),
                    f"promoted file exists: {relative_path}",
                )
            )

    failures = [line for ok, line in results if not ok]
    for _ok, line in results:
        print(line)

    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
