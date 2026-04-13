from __future__ import annotations

import argparse

from coordination_core.constants import (
    API_CONTRACT_DOCUMENT_ID,
    BACKEND_CONTRACT_TASK_TITLE,
    BACKEND_IMPLEMENTATION_DOCUMENT_ID,
    BACKEND_IMPLEMENTATION_TASK_TITLE,
    DEFAULT_BLUEPRINT_NAME,
    FRONTEND_CONTRACT_TASK_TITLE,
    FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
    FRONTEND_IMPLEMENTATION_TASK_TITLE,
    INTEGRATION_REVIEW_DOCUMENT_ID,
    PRIMARY_PROJECT_NAME,
)
from coordination_core.project_blueprints import build_blueprint_supervisor_tasks, detect_project_blueprint
from coordination_core.supervisor_support import (
    build_sync_summary,
    ensure_api_contract_document,
    get_api_contract_status,
    get_document_status,
    maybe_create_agentic_followup,
    maybe_refresh_integration_review_package,
    repair_api_contract_document,
)
from db import (
    count_open_tasks,
    create_task,
    fetch_all_tasks,
    fetch_next_task_number,
    fetch_supervisor_updates_for_project,
    get_agent_by_agent_id,
    get_document,
    get_startup_resume,
    mark_message_processed,
    update_document_with_lock,
)
from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    BACKEND_IMPLEMENTATION_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
    db_task_type_for_route,
    embed_route_in_description,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run one supervisor reconciliation pass for a specific project."
    )
    parser.add_argument("--project-name", default=PRIMARY_PROJECT_NAME)
    return parser.parse_args()


def maybe_seed_tasks(project_name: str, pending_update_count: int) -> None:
    # The supervisor only seeds when the project has fully converged for the
    # current wave. Otherwise it would create duplicate tasks faster than
    # workers can close them.
    if pending_update_count > 0:
        print(f"Pending updates exist: {pending_update_count}, skip seeding new tasks.")
        return

    open_task_count = count_open_tasks(project_name=project_name)
    if open_task_count > 0:
        print(f"Open tasks already exist: {open_task_count}")
        return

    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    api_contract_status = get_api_contract_status(api_contract)
    backend_implementation = get_document(BACKEND_IMPLEMENTATION_DOCUMENT_ID)
    frontend_implementation = get_document(FRONTEND_IMPLEMENTATION_DOCUMENT_ID)
    backend_implementation_status = get_document_status(backend_implementation)
    frontend_implementation_status = get_document_status(frontend_implementation)
    tasks = fetch_all_tasks(limit=200, project_name=project_name)
    blueprint_name = detect_project_blueprint(project_name)
    next_num = fetch_next_task_number()

    created_task_ids: list[str] = []

    blueprint_specs = build_blueprint_supervisor_tasks(
        project_name=project_name,
        blueprint_name=blueprint_name,
        api_contract_status=api_contract_status,
        backend_implementation_status=backend_implementation_status,
        frontend_implementation_status=frontend_implementation_status,
        tasks=tasks,
    )
    if blueprint_name != DEFAULT_BLUEPRINT_NAME and blueprint_specs:
        for spec in blueprint_specs:
            task_id = f"task-{next_num:06d}"
            create_task(
                task_id=task_id,
                project_name=project_name,
                title=str(spec["title"]),
                description=embed_route_in_description(str(spec["description"]), str(spec["route"])),
                task_type=db_task_type_for_route(str(spec["route"])),
                priority=int(spec["priority"]),
                creator_agent_id="codex-supervisor",
                assignee_agent_id=str(spec["assignee_agent_id"]),
                reviewer_agent_id="codex-supervisor",
                related_document_id=spec.get("related_document_id"),
            )
            created_task_ids.append(task_id)
            next_num += 1
        print(f"Created tasks: {', '.join(created_task_ids)}")
        return

    if not api_contract_status["backend_ready"]:
        if not api_contract_status["exists"]:
            api_contract = ensure_api_contract_document(project_name, "codex-supervisor")
            api_contract_status = get_api_contract_status(api_contract)
        backend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=backend_task_id,
            project_name=project_name,
            title=BACKEND_CONTRACT_TASK_TITLE,
            description=embed_route_in_description(
                "Create backend section in shared api-contract for message polling and task reporting.",
                BACKEND_CONTRACT_ROUTE,
            ),
            task_type=db_task_type_for_route(BACKEND_CONTRACT_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="codex-backend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(backend_task_id)
        next_num += 1

    if not api_contract_status["frontend_ready"]:
        frontend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=frontend_task_id,
            project_name=project_name,
            title=FRONTEND_CONTRACT_TASK_TITLE,
            description=embed_route_in_description(
                "Review and update frontend section in shared api-contract for polling/task update flows.",
                FRONTEND_STRUCTURED_CONTRACT_ROUTE,
            ),
            task_type=db_task_type_for_route(FRONTEND_STRUCTURED_CONTRACT_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="gemini-frontend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(frontend_task_id)
        next_num += 1

    if created_task_ids:
        print(f"Created tasks: {', '.join(created_task_ids)}")
        return

    # Supervisor now trusts worker reports and implementation documents rather
    # than probing the local workspace. That keeps orchestration stable even
    # when Codex and Gemini operate from different platform-visible roots.
    if not backend_implementation_status["exists"]:
        backend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=backend_task_id,
            project_name=project_name,
            title=BACKEND_IMPLEMENTATION_TASK_TITLE,
            description=embed_route_in_description(
                "Implement backend endpoints using the finalized shared api-contract.",
                BACKEND_IMPLEMENTATION_ROUTE,
            ),
            task_type=db_task_type_for_route(BACKEND_IMPLEMENTATION_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="codex-backend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(backend_task_id)
        next_num += 1

    if not frontend_implementation_status["exists"]:
        frontend_task_id = f"task-{next_num:06d}"
        create_task(
            task_id=frontend_task_id,
            project_name=project_name,
            title=FRONTEND_IMPLEMENTATION_TASK_TITLE,
            description=embed_route_in_description(
                "Implement frontend client behavior against the finalized shared api-contract.",
                FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
            ),
            task_type=db_task_type_for_route(FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE),
            priority=3,
            creator_agent_id="codex-supervisor",
            assignee_agent_id="gemini-frontend",
            reviewer_agent_id="codex-supervisor",
            related_document_id=API_CONTRACT_DOCUMENT_ID,
        )
        created_task_ids.append(frontend_task_id)

    if created_task_ids:
        print(f"Created tasks: {', '.join(created_task_ids)}")
    else:
        print("No new tasks seeded. Shared API contract and follow-up tasks are already in place.")

def run_supervisor(project_name: str) -> None:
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

    current_tasks = fetch_all_tasks(limit=100, project_name=project_name)
    repair_api_contract_document(project_name, current_tasks, agent_id)

    pending_updates = fetch_supervisor_updates_for_project(project_name, limit=20)
    print(f"Pending supervisor updates: {len(pending_updates)}")

    for msg in pending_updates:
        print(f"Reviewing {msg['message_id']} from {msg.get('from_agent')}")
        maybe_create_agentic_followup(msg, current_tasks)
        mark_message_processed(msg["message_id"])

    # 先收尾，再决定是否派新任务
    maybe_seed_tasks(project_name, len(pending_updates))

    # 重新读取任务状态，确保 summary 是最新的
    tasks = fetch_all_tasks(limit=50, project_name=project_name)
    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    backend_implementation = get_document(BACKEND_IMPLEMENTATION_DOCUMENT_ID)
    frontend_implementation = get_document(FRONTEND_IMPLEMENTATION_DOCUMENT_ID)
    integration_review = maybe_refresh_integration_review_package(
        tasks,
        api_contract,
        backend_implementation,
        frontend_implementation,
    )
    if not integration_review:
        integration_review = get_document(INTEGRATION_REVIEW_DOCUMENT_ID)
    summary_content = build_sync_summary(
        pending_updates,
        tasks,
        api_contract,
        backend_implementation,
        frontend_implementation,
        integration_review,
    )

    update_document_with_lock(
        document_id="project-sync-summary",
        project_name=project_name,
        title="Project Sync Summary",
        document_type="sync_summary",
        storage_type="db",
        source_agent_id=agent_id,
        build_content=lambda _current: summary_content,
    )

    print("Supervisor summary updated.")


if __name__ == "__main__":
    args = parse_args()
    run_supervisor(args.project_name)
