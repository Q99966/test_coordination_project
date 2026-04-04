from __future__ import annotations

import argparse

from db import create_task, fetch_all_tasks, fetch_next_task_number
from task_routing import FRONTEND_AGENTIC_ROUTE, db_task_type_for_route, detect_route, embed_route_in_description


DEFAULT_PROJECT_NAME = "voice-assistant"
DEFAULT_TITLE = "Refactor frontend dashboard shell across multiple files"
DEFAULT_DESCRIPTION = (
    "Inspect the current frontend workspace and propose a multi-file refactor that improves task polling,"
    " task update acknowledgement visibility, and overall demo operator ergonomics."
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed a frontend agentic task using the route-marker convention compatible with the current tasks schema."
    )
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--title", default=DEFAULT_TITLE)
    parser.add_argument("--description", default=DEFAULT_DESCRIPTION)
    parser.add_argument("--priority", type=int, default=4)
    parser.add_argument("--related-document-id", default="api-contract")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def find_existing_open_agentic_task(project_name: str, title: str) -> dict | None:
    tasks = fetch_all_tasks(limit=200, project_name=project_name)
    for task in tasks:
        if task.get("status") not in {"todo", "doing", "blocked", "review"}:
            continue
        if detect_route(task) != FRONTEND_AGENTIC_ROUTE:
            continue
        if task.get("title") == title:
            return task
    return None


def main() -> None:
    args = parse_args()

    existing = find_existing_open_agentic_task(args.project_name, args.title)
    if existing:
        print(f"Existing open agentic task: {existing['task_id']}")
        print(f"Project: {existing['project_name']}")
        print(f"Title: {existing['title']}")
        print(f"Status: {existing['status']}")
        return

    task_id = f"task-{fetch_next_task_number():06d}"
    description = embed_route_in_description(args.description, FRONTEND_AGENTIC_ROUTE)

    if args.dry_run:
        print("Dry run only. Task would be created with:")
        print(f"  task_id={task_id}")
        print(f"  project_name={args.project_name}")
        print(f"  title={args.title}")
        print(f"  task_type={db_task_type_for_route(FRONTEND_AGENTIC_ROUTE)}")
        print(f"  related_document_id={args.related_document_id}")
        print(f"  description={description}")
        return

    create_task(
        task_id=task_id,
        project_name=args.project_name,
        title=args.title,
        description=description,
        task_type=db_task_type_for_route(FRONTEND_AGENTIC_ROUTE),
        priority=args.priority,
        creator_agent_id="codex-supervisor",
        assignee_agent_id="gemini-frontend",
        reviewer_agent_id="codex-supervisor",
        related_document_id=args.related_document_id,
    )
    print(f"Created agentic frontend task: {task_id}")


if __name__ == "__main__":
    main()
