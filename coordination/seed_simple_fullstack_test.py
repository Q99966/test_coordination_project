from __future__ import annotations

import argparse

from db import create_task, fetch_all_tasks, fetch_next_task_number
from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    BACKEND_IMPLEMENTATION_ROUTE,
    FRONTEND_AGENTIC_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    db_task_type_for_route,
    detect_route,
    embed_route_in_description,
)


DEFAULT_PROJECT_NAME = "voice-assistant"
DEFAULT_RELATED_DOCUMENT_ID = "api-contract"


TASK_SPECS = [
    {
        "title": "Draft notes app backend API contract",
        "route": BACKEND_CONTRACT_ROUTE,
        "assignee_agent_id": "codex-backend",
        "priority": 2,
        "description": (
            "Draft the backend section of the shared notes app API contract. "
            "Cover GET /api/notes and POST /api/notes, define the note shape, and confirm that in-memory storage is acceptable for the prototype."
        ),
    },
    {
        "title": "Review notes app API contract from frontend perspective",
        "route": FRONTEND_STRUCTURED_CONTRACT_ROUTE,
        "assignee_agent_id": "gemini-frontend",
        "priority": 3,
        "description": (
            "Review the notes app API contract from the frontend side. Confirm that list and create-note flows expose stable fields, "
                "clear acknowledgement behavior, and enough data to render a minimal UI."
        ),
    },
    {
        "title": "Implement simple notes API backend",
        "route": BACKEND_IMPLEMENTATION_ROUTE,
        "assignee_agent_id": "codex-backend",
        "priority": 3,
        "description": (
            "Build a minimal backend for a notes app with GET /api/notes and POST /api/notes. "
            "Keep storage in memory only. Use the finalized notes app api-contract and produce a backend implementation artifact at generated/notes_backend.py."
        ),
    },
    {
        "title": "Propose notes app HTML file only",
        "route": FRONTEND_AGENTIC_ROUTE,
        "assignee_agent_id": "gemini-frontend",
        "priority": 4,
        "description": (
            "Inspect the current workspace and propose only the HTML shell for the notes app. "
            "Return code_artifact.code_path exactly \"frontend/index.html\". "
            "Do not inline full CSS or full JavaScript. Link to \"frontend/styles/app.css\" and \"frontend/js/app.js\" as external files."
        ),
    },
    {
        "title": "Propose notes app CSS file only",
        "route": FRONTEND_AGENTIC_ROUTE,
        "assignee_agent_id": "gemini-frontend",
        "priority": 4,
        "description": (
            "Inspect the current workspace and propose only the CSS file for the notes app. "
            "Return code_artifact.code_path exactly \"frontend/styles/app.css\". "
            "Return CSS only; do not return HTML or JavaScript."
        ),
    },
    {
        "title": "Propose notes app JS file only",
        "route": FRONTEND_AGENTIC_ROUTE,
        "assignee_agent_id": "gemini-frontend",
        "priority": 4,
        "description": (
            "Inspect the current workspace and propose only the frontend JavaScript file for the notes app. "
            "Return code_artifact.code_path exactly \"frontend/js/app.js\". "
            "Return JavaScript only; do not return HTML or CSS. "
            "Include loading notes, submitting a new note, refreshing the list, and showing submit success or error feedback."
        ),
    },
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed a controlled simple fullstack workflow test across backend, structured frontend, and agentic frontend lanes."
    )
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--related-document-id", default=DEFAULT_RELATED_DOCUMENT_ID)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def find_existing_open_task(project_name: str, title: str, route: str) -> dict | None:
    tasks = fetch_all_tasks(limit=300, project_name=project_name)
    for task in tasks:
        if task.get("status") not in {"todo", "doing", "blocked", "review"}:
            continue
        if task.get("title") != title:
            continue
        if detect_route(task) != route:
            continue
        return task
    return None


def main() -> None:
    args = parse_args()
    next_num = fetch_next_task_number()
    created = 0

    for spec in TASK_SPECS:
        existing = find_existing_open_task(args.project_name, spec["title"], spec["route"])
        if existing:
            print(f"Existing open task: {existing['task_id']} | {existing['title']} | status={existing['status']}")
            continue

        task_id = f"task-{next_num:06d}"
        next_num += 1
        description = embed_route_in_description(spec["description"], spec["route"])

        if args.dry_run:
            print(
                f"DRY RUN | {task_id} | {spec['title']} | route={spec['route']} | "
                f"assignee={spec['assignee_agent_id']} | task_type={db_task_type_for_route(spec['route'])}"
            )
            continue

        create_task(
            task_id=task_id,
            project_name=args.project_name,
            title=spec["title"],
            description=description,
            task_type=db_task_type_for_route(spec["route"]),
            priority=spec["priority"],
            creator_agent_id="codex-supervisor",
            assignee_agent_id=spec["assignee_agent_id"],
            reviewer_agent_id="codex-supervisor",
            related_document_id=args.related_document_id,
        )
        created += 1
        print(f"Created task: {task_id} | {spec['title']}")

    if args.dry_run:
        print("Dry run only. No tasks were created.")
    else:
        print(f"Created {created} task(s).")


if __name__ == "__main__":
    main()
