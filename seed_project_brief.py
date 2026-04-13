from __future__ import annotations

import argparse
from pathlib import Path

from coordination_core.project_blueprints import (
    build_initial_blueprint_tasks,
    detect_project_blueprint,
)
from db import create_task, fetch_all_tasks, fetch_next_task_number, upsert_document
from task_routing import (
    db_task_type_for_route,
    detect_route,
    embed_route_in_description,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
)


DEFAULT_PROJECT_NAME = "voice-assistant"
DEFAULT_SOURCE_AGENT_ID = "codex-supervisor"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create or update a project brief document and optionally seed the first contract task "
            "for supervisor-driven coordination."
        )
    )
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--document-id", help="Defaults to <project-name>-project-brief.")
    parser.add_argument("--title", help="Defaults to '<project-name> Project Brief'.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--brief-text", help="Inline project brief text.")
    group.add_argument("--brief-file", help="Path to a markdown or text file containing the project brief.")
    group.add_argument("--stdin", action="store_true", help="Read brief content from stdin.")
    parser.add_argument(
        "--seed-initial-tasks",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Create the initial backend contract task that references the brief document.",
    )
    parser.add_argument("--backend-priority", type=int, default=3)
    parser.add_argument("--frontend-priority", type=int, default=3)
    parser.add_argument(
        "--seed-frontend-brief-task",
        action="store_true",
        help=(
            "Also seed a separate frontend brief review task. Disabled by default because supervisor will "
            "later create the standard frontend API-contract review task after the backend draft exists."
        ),
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def load_brief_content(args: argparse.Namespace) -> str:
    if args.brief_text:
        return args.brief_text.strip()
    if args.brief_file:
        return Path(args.brief_file).read_text(encoding="utf-8").strip()
    if args.stdin:
        import sys

        return sys.stdin.read().strip()
    raise ValueError("No brief input was provided.")


def format_brief(project_name: str, title: str, raw_content: str) -> str:
    if raw_content.lstrip().startswith("#"):
        return raw_content
    return "\n".join(
        [
            f"# {title}",
            "",
            "## Goal",
            raw_content,
            "",
            "## Notes",
            f"- Project name: {project_name}",
            "- This brief is the shared starting context for supervisor task decomposition.",
        ]
    )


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


def initial_task_specs(project_name: str, document_id: str, args: argparse.Namespace, raw_content: str) -> list[dict[str, object]]:
    blueprint_name = detect_project_blueprint(project_name, raw_content)
    specs = build_initial_blueprint_tasks(project_name, document_id, blueprint_name)

    # Keep the default startup path minimal: backend drafts the shared contract
    # first, then supervisor seeds the canonical frontend API-contract review
    # task. This avoids creating two different frontend contract-review tasks
    # that overlap but use different titles.
    if args.seed_frontend_brief_task:
        specs.append(
            {
                "title": f"Review frontend contract needs for {project_name}",
                "route": FRONTEND_STRUCTURED_CONTRACT_ROUTE,
                "assignee_agent_id": "gemini-frontend",
                "priority": args.frontend_priority,
                "description": (
                    f"Read `{document_id}` and review the frontend/client requirements for the first iteration of {project_name}. "
                    "Confirm what the frontend needs from the shared contract and whether the first slice is implementable."
                ),
            }
        )
    return specs


def main() -> None:
    args = parse_args()
    project_name = args.project_name
    document_id = args.document_id or f"{project_name}-project-brief"
    title = args.title or f"{project_name} Project Brief"
    raw_content = load_brief_content(args)
    if not raw_content:
        raise SystemExit("Project brief content is empty.")

    formatted_content = format_brief(project_name, title, raw_content)

    print(f"Project: {project_name}")
    print(f"Document ID: {document_id}")
    print(f"Document Title: {title}")

    if args.dry_run:
        print("DRY RUN | Project brief would be upserted.")
    else:
        upsert_document(
            document_id=document_id,
            project_name=project_name,
            title=title,
            document_type="design",
            storage_type="db",
            content=formatted_content,
            source_agent_id=DEFAULT_SOURCE_AGENT_ID,
        )
        print("Upserted project brief document.")

    if not args.seed_initial_tasks:
        print("Initial task seeding disabled.")
        return

    next_num = fetch_next_task_number()
    created = 0

    for spec in initial_task_specs(project_name, document_id, args, raw_content):
        existing = find_existing_open_task(project_name, spec["title"], spec["route"])
        if existing:
            print(f"Existing open task: {existing['task_id']} | {existing['title']} | status={existing['status']}")
            continue

        task_id = f"task-{next_num:06d}"
        next_num += 1
        description = embed_route_in_description(str(spec["description"]), str(spec["route"]))

        if args.dry_run:
            print(
                f"DRY RUN | {task_id} | {spec['title']} | route={spec['route']} | "
                f"assignee={spec['assignee_agent_id']} | task_type={db_task_type_for_route(str(spec['route']))}"
            )
            continue

        create_task(
            task_id=task_id,
            project_name=project_name,
            title=str(spec["title"]),
            description=description,
            task_type=db_task_type_for_route(str(spec["route"])),
            priority=int(spec["priority"]),
            creator_agent_id=DEFAULT_SOURCE_AGENT_ID,
            assignee_agent_id=str(spec["assignee_agent_id"]),
            reviewer_agent_id=DEFAULT_SOURCE_AGENT_ID,
            related_document_id=document_id,
        )
        created += 1
        print(f"Created task: {task_id} | {spec['title']}")

    if args.dry_run:
        print("Dry run only. No tasks were created.")
    else:
        print(f"Created {created} initial task(s).")


if __name__ == "__main__":
    main()
