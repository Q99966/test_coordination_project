from __future__ import annotations

from datetime import datetime

from db import create_task, fetch_next_task_number, get_document, update_document_with_lock, upsert_document
from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    FRONTEND_AGENTIC_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    db_task_type_for_route,
    detect_route,
    embed_route_in_description,
    frontend_execution_mode,
)

from .constants import (
    API_CONTRACT_DOCUMENT_ID,
    BACKEND_CONTRACT_TASK_TITLE,
    BACKEND_IMPLEMENTATION_DOCUMENT_ID,
    BACKEND_IMPLEMENTATION_TASK_TITLE,
    FRONTEND_AGENTIC_FOLLOWUP_SUFFIX,
    FRONTEND_CONTRACT_TASK_TITLE,
    FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
    FRONTEND_IMPLEMENTATION_TASK_TITLE,
    INTEGRATION_REVIEW_DOCUMENT_ID,
)
from .contracts import (
    build_backend_contract_block,
    build_frontend_contract_block,
    extract_contract_block,
    has_contract_content,
    render_api_contract_document,
)

# Supervisor support isolates high-churn coordination policy from the CLI
# entrypoint. The entry script should mostly orchestrate passes, not embed all
# document-repair, summary, and reroute behavior inline.

def get_api_contract_status(document: dict | None) -> dict[str, object]:
    if not document:
        return {
            "exists": False,
            "version": None,
            "updated_at": None,
            "source_agent": None,
            "backend_ready": False,
            "frontend_ready": False,
            "well_formed": False,
        }

    content = document.get("content") or ""
    backend_block = extract_contract_block(content, "backend")
    frontend_block = extract_contract_block(content, "frontend")
    well_formed = all(
        marker in content
        for marker in (
            "<!-- BEGIN:backend -->",
            "<!-- END:backend -->",
            "<!-- BEGIN:frontend -->",
            "<!-- END:frontend -->",
        )
    )
    return {
        "exists": True,
        "version": document.get("version"),
        "updated_at": document.get("updated_at"),
        "source_agent": document.get("source_agent"),
        "backend_ready": has_contract_content(backend_block),
        "frontend_ready": has_contract_content(frontend_block),
        "well_formed": well_formed,
    }


def build_empty_api_contract_document() -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# Shared API Contract",
        "",
        f"Updated at: {now}",
        "",
        "## Goal",
        "",
        "Coordinate backend and frontend around the same task polling and task update APIs.",
        "",
        "## Backend Draft",
        "",
        "<!-- BEGIN:backend -->",
        "_Pending backend draft._",
        "<!-- END:backend -->",
        "",
        "## Frontend Review",
        "",
        "<!-- BEGIN:frontend -->",
        "_Pending frontend review._",
        "<!-- END:frontend -->",
        "",
        "## Alignment Status",
        "",
        "- Backend section: pending",
        "- Frontend section: pending",
        "- Supervisor can seed implementation tasks: no",
    ]
    return "\n".join(lines)


def ensure_api_contract_document(project_name: str, source_agent_id: str) -> dict[str, object]:
    document = get_document(API_CONTRACT_DOCUMENT_ID)
    if document:
        return document

    upsert_document(
        document_id=API_CONTRACT_DOCUMENT_ID,
        project_name=project_name,
        title="Shared API Contract",
        document_type="api_contract",
        storage_type="db",
        content=build_empty_api_contract_document(),
        source_agent_id=source_agent_id,
    )
    print("Initialized shared document: api-contract")
    return get_document(API_CONTRACT_DOCUMENT_ID) or {}


def latest_task_by_route(tasks: list[dict], route: str) -> dict | None:
    matching = [task for task in tasks if detect_route(task) == route]
    if not matching:
        return None
    return matching[-1]


def repair_api_contract_document(project_name: str, tasks: list[dict], source_agent_id: str) -> dict[str, object]:
    document = ensure_api_contract_document(project_name, source_agent_id)
    status = get_api_contract_status(document)
    if status["well_formed"]:
        return document

    backend_task = latest_task_by_route(tasks, BACKEND_CONTRACT_ROUTE)
    frontend_task = latest_task_by_route(tasks, FRONTEND_STRUCTURED_CONTRACT_ROUTE)
    backend_block = build_backend_contract_block(backend_task) if backend_task else ""
    frontend_block = build_frontend_contract_block(frontend_task) if frontend_task else ""

    rebuilt_content = render_api_contract_document(backend_block, frontend_block)
    update_document_with_lock(
        document_id=API_CONTRACT_DOCUMENT_ID,
        project_name=project_name,
        title="Shared API Contract",
        document_type="api_contract",
        storage_type="db",
        source_agent_id=source_agent_id,
        build_content=lambda _current: rebuilt_content,
    )
    print("Repaired malformed shared document: api-contract")
    return get_document(API_CONTRACT_DOCUMENT_ID) or {}


def get_document_status(document: dict | None) -> dict[str, object]:
    if not document:
        return {
            "exists": False,
            "version": None,
            "source_agent": None,
        }
    return {
        "exists": True,
        "version": document.get("version"),
        "source_agent": document.get("source_agent"),
    }


def summarize_document_lines(content: str, limit: int = 4) -> list[str]:
    lines: list[str] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("<!--") and line.endswith("-->"):
            continue
        if line.startswith("Updated at:"):
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        lines.append(line)
        if len(lines) >= limit:
            break
    return lines


def extract_reported_artifacts(text: str) -> list[str]:
    artifacts: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        for prefix in ("Code artifact written:", "Code artifact path redirected from:"):
            if line.startswith(prefix):
                value = line[len(prefix) :].strip()
                if value and value.lower() != "none":
                    artifacts.append(value)
    return artifacts


def collect_reported_artifacts(tasks: list[dict]) -> list[str]:
    seen: set[str] = set()
    artifacts: list[str] = []
    for task in tasks:
        result_summary = task.get("result_summary") or ""
        for artifact in extract_reported_artifacts(result_summary):
            if artifact in seen:
                continue
            seen.add(artifact)
            artifacts.append(artifact)
    return artifacts


def collect_reported_agentic_proposals(tasks: list[dict]) -> list[str]:
    proposals: list[str] = []
    for artifact in collect_reported_artifacts(tasks):
        normalized = artifact.replace("\\", "/")
        if "generated/agentic/proposals/" in normalized:
            proposals.append(artifact)
    return proposals


def collect_latest_timestamp(*sources: object) -> datetime | None:
    latest: datetime | None = None
    for source in sources:
        if not source:
            continue

        records = source if isinstance(source, list) else [source]
        for record in records:
            if not isinstance(record, dict):
                continue
            for field_name in ("updated_at", "created_at"):
                value = record.get(field_name)
                if isinstance(value, datetime) and (latest is None or value > latest):
                    latest = value
    return latest


def render_stable_updated_at(*sources: object) -> str | None:
    # Supervisor loops frequently. Deriving the timestamp from the latest
    # relevant task/message/document keeps these documents stable during idle
    # polling instead of rewriting them every pass with wall-clock time.
    latest = collect_latest_timestamp(*sources)
    if latest is None:
        return None
    return latest.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def task_lane_summary(task: dict) -> str:
    route = detect_route(task)
    task_type = task.get("task_type") or "unknown"
    if task_type != "frontend":
        return f"type={task_type}"
    mode = frontend_execution_mode(task)
    if route:
        return f"type={task_type} | mode={mode} | route={route}"
    return f"type={task_type} | mode={mode}"


def build_frontend_lane_lines(tasks: list[dict]) -> list[str]:
    frontend_tasks = [task for task in tasks if (task.get("task_type") or "").lower() == "frontend"]
    if not frontend_tasks:
        return ["No frontend tasks."]

    open_frontend_tasks = [task for task in frontend_tasks if task.get("status") in {"todo", "doing", "blocked", "review"}]
    structured_open = [task for task in open_frontend_tasks if frontend_execution_mode(task) == "structured"]
    agentic_open = [task for task in open_frontend_tasks if frontend_execution_mode(task) == "agentic"]
    rerouted = [
        task
        for task in agentic_open
        if FRONTEND_AGENTIC_FOLLOWUP_SUFFIX.strip() in (task.get("title") or "")
    ]

    lines = [
        f"- Open structured frontend tasks: {len(structured_open)}",
        f"- Open agentic frontend tasks: {len(agentic_open)}",
        f"- Auto-rerouted agentic follow-ups: {len(rerouted)}",
    ]

    for task in open_frontend_tasks:
        route = detect_route(task) or "legacy"
        lines.append(
            f"- [{task['status']}] {task['task_id']} | mode={frontend_execution_mode(task)} | route={route} | {task['title']}"
        )
    return lines


def is_wrong_execution_mode_blocker(message: dict) -> bool:
    if message.get("from_agent") != "gemini-frontend":
        return False
    content = (message.get("content") or "").lower()
    title = (message.get("title") or "").lower()
    return "structured frontend tasks only" in content and "task blocked:" in title


def find_open_agentic_followup(tasks: list[dict], original_task_id: str) -> dict | None:
    expected_marker = f"Source task: {original_task_id}"
    for task in tasks:
        if task.get("status") not in {"todo", "doing", "blocked", "review"}:
            continue
        if detect_route(task) != FRONTEND_AGENTIC_ROUTE:
            continue
        description = task.get("description") or ""
        if expected_marker in description:
            return task
    return None


def maybe_create_agentic_followup(message: dict, tasks: list[dict]) -> str | None:
    if not is_wrong_execution_mode_blocker(message):
        return None

    correlation_id = message.get("correlation_id")
    if not correlation_id:
        return None

    original_task = next((task for task in tasks if task.get("task_id") == correlation_id), None)
    if not original_task:
        return None

    if detect_route(original_task) != FRONTEND_AGENTIC_ROUTE:
        return None

    existing_followup = find_open_agentic_followup(tasks, correlation_id)
    if existing_followup:
        print(f"Agentic follow-up already open for {correlation_id}: {existing_followup['task_id']}")
        return existing_followup["task_id"]

    task_id = f"task-{fetch_next_task_number():06d}"
    followup_title = original_task["title"]
    if FRONTEND_AGENTIC_FOLLOWUP_SUFFIX.strip() not in followup_title:
        followup_title = f"{followup_title}{FRONTEND_AGENTIC_FOLLOWUP_SUFFIX}"

    followup_description = embed_route_in_description(
        "\n".join(
            [
                f"Source task: {correlation_id}",
                original_task.get("description") or "",
                "This follow-up was auto-created by supervisor after the structured frontend worker rejected the task due to execution mode mismatch.",
            ]
        ).strip(),
        FRONTEND_AGENTIC_ROUTE,
    )
    create_task(
        task_id=task_id,
        project_name=original_task["project_name"],
        title=followup_title,
        description=followup_description,
        task_type=db_task_type_for_route(FRONTEND_AGENTIC_ROUTE),
        priority=original_task.get("priority") or 3,
        creator_agent_id="codex-supervisor",
        assignee_agent_id="gemini-frontend",
        reviewer_agent_id="codex-supervisor",
        related_document_id=original_task.get("related_document_id"),
    )
    tasks.append(
        {
            "task_id": task_id,
            "project_name": original_task["project_name"],
            "title": followup_title,
            "description": followup_description,
            "task_type": db_task_type_for_route(FRONTEND_AGENTIC_ROUTE),
            "status": "todo",
            "priority": original_task.get("priority") or 3,
            "related_document_id": original_task.get("related_document_id"),
            "assignee_agent": "gemini-frontend",
        }
    )
    print(f"Created agentic follow-up task: {task_id} for {correlation_id}")
    return task_id


def build_integration_review_package(
    tasks: list[dict],
    api_contract: dict,
    backend_implementation: dict,
    frontend_implementation: dict,
) -> str:
    stable_updated_at = render_stable_updated_at(
        tasks,
        api_contract,
        backend_implementation,
        frontend_implementation,
    )
    relevant_titles = {
        BACKEND_CONTRACT_TASK_TITLE,
        FRONTEND_CONTRACT_TASK_TITLE,
        BACKEND_IMPLEMENTATION_TASK_TITLE,
        FRONTEND_IMPLEMENTATION_TASK_TITLE,
    }
    relevant_tasks = [task for task in tasks if task.get("title") in relevant_titles]
    open_relevant_tasks = [
        task for task in relevant_tasks if task.get("status") in {"todo", "doing", "blocked", "review"}
    ]
    reported_artifacts = collect_reported_artifacts(relevant_tasks)
    acceptance_ready = len(open_relevant_tasks) == 0

    lines = [
        "# Integration Review Package",
        "",
        "## Acceptance Summary",
        "",
        f"- Shared API contract version: {api_contract.get('version')}",
        f"- Backend implementation plan version: {backend_implementation.get('version')}",
        f"- Frontend implementation plan version: {frontend_implementation.get('version')}",
        f"- Relevant tasks completed: {len(relevant_tasks) - len(open_relevant_tasks)}/{len(relevant_tasks)}",
        f"- Worker-reported artifacts captured: {len(reported_artifacts)}",
        f"- Acceptance decision: {'accepted for delivery handoff' if acceptance_ready else 'pending follow-up'}",
        "",
        "## Reviewed Artifacts",
        "",
        f"### {API_CONTRACT_DOCUMENT_ID}",
        f"- Updated by: {api_contract.get('source_agent')}",
    ]
    if stable_updated_at:
        lines[2:2] = [f"Updated at: {stable_updated_at}", ""]

    for line in summarize_document_lines(api_contract.get("content") or ""):
        lines.append(f"- {line}")

    lines.extend(
        [
            "",
            f"### {BACKEND_IMPLEMENTATION_DOCUMENT_ID}",
            f"- Updated by: {backend_implementation.get('source_agent')}",
        ]
    )
    for line in summarize_document_lines(backend_implementation.get("content") or ""):
        lines.append(f"- {line}")

    lines.extend(
        [
            "",
            f"### {FRONTEND_IMPLEMENTATION_DOCUMENT_ID}",
            f"- Updated by: {frontend_implementation.get('source_agent')}",
        ]
    )
    for line in summarize_document_lines(frontend_implementation.get("content") or ""):
        lines.append(f"- {line}")

    lines.extend(
        [
            "",
            "## Worker-Reported Artifacts",
            "",
        ]
    )
    if reported_artifacts:
        for artifact in reported_artifacts:
            lines.append(f"- {artifact}")
    else:
        lines.append("- No worker-reported artifacts recorded yet.")

    lines.extend(["", "## Recommended Next Actions", ""])
    if acceptance_ready:
        lines.extend(
            [
                "- Start integrating the generated backend and frontend stubs into the real runtime entry points.",
                "- Keep future changes synchronized by revising `api-contract` before changing request/response fields.",
                "- Use this package as the handoff document for code delivery and verification.",
            ]
        )
    else:
        lines.extend(
            [
                "- Resolve remaining open or blocked tasks before delivery handoff.",
                "- Refresh implementation plans after any API contract changes.",
                "- Validate reported artifacts in the active workspace before final acceptance.",
            ]
        )

    return "\n".join(lines)


def maybe_refresh_integration_review_package(
    tasks: list[dict],
    api_contract: dict | None,
    backend_implementation: dict | None,
    frontend_implementation: dict | None,
) -> dict | None:
    if not (api_contract and backend_implementation and frontend_implementation):
        return None

    relevant_titles = {
        BACKEND_CONTRACT_TASK_TITLE,
        FRONTEND_CONTRACT_TASK_TITLE,
        BACKEND_IMPLEMENTATION_TASK_TITLE,
        FRONTEND_IMPLEMENTATION_TASK_TITLE,
    }
    open_relevant_tasks = [
        task
        for task in tasks
        if task.get("title") in relevant_titles and task.get("status") in {"todo", "doing", "blocked", "review"}
    ]
    if open_relevant_tasks:
        return None

    upsert_document(
        document_id=INTEGRATION_REVIEW_DOCUMENT_ID,
        project_name=tasks[0]["project_name"],
        title="Integration Review Package",
        document_type="decision_log",
        storage_type="db",
        content=build_integration_review_package(
            tasks,
            api_contract,
            backend_implementation,
            frontend_implementation,
        ),
        source_agent_id="codex-supervisor",
    )
    return get_document(INTEGRATION_REVIEW_DOCUMENT_ID)


def build_sync_summary(
    messages: list[dict],
    tasks: list[dict],
    api_contract: dict | None,
    backend_implementation: dict | None,
    frontend_implementation: dict | None,
    integration_review: dict | None,
) -> str:
    stable_updated_at = render_stable_updated_at(
        tasks,
        messages,
        api_contract,
        backend_implementation,
        frontend_implementation,
        integration_review,
    )
    api_contract_status = get_api_contract_status(api_contract)
    backend_implementation_status = get_document_status(backend_implementation)
    frontend_implementation_status = get_document_status(frontend_implementation)
    integration_review_status = get_document_status(integration_review)
    reported_artifacts = collect_reported_artifacts(tasks)
    agentic_proposals = collect_reported_agentic_proposals(tasks)
    lines = ["# Project Sync Summary", ""]
    if stable_updated_at:
        lines.extend([f"Updated at: {stable_updated_at}", ""])
    lines.extend(["## Task Overview", ""])

    if not tasks:
        lines.append("No tasks.")
    else:
        for task in tasks:
            lines.append(
                f"- [{task['status']}] {task['task_id']} | {task['title']} | assignee={task.get('assignee_agent')} | {task_lane_summary(task)}"
            )

    lines.extend(["", "## Frontend Execution Lanes", ""])
    lines.extend(build_frontend_lane_lines(tasks))

    lines.extend(["", "## Shared Documents", ""])

    if not api_contract_status["exists"]:
        lines.append("- api-contract: not created yet")
    else:
        if not api_contract_status["well_formed"]:
            next_gate_line = "- Next seeding gate: repair malformed api-contract document"
        elif not (api_contract_status["backend_ready"] and api_contract_status["frontend_ready"]):
            next_gate_line = "- Next seeding gate: wait for both backend/frontend contract updates"
        elif backend_implementation_status["exists"] and frontend_implementation_status["exists"]:
            next_gate_line = "- Next seeding gate: implementation artifacts already ready"
        else:
            next_gate_line = "- Next seeding gate: implementation tasks allowed"

        lines.extend(
            [
                f"### {API_CONTRACT_DOCUMENT_ID}",
                f"- Version: {api_contract_status['version']}",
                f"- Updated by: {api_contract_status['source_agent']}",
                f"- Structure: {'valid' if api_contract_status['well_formed'] else 'malformed'}",
                f"- Backend section: {'ready' if api_contract_status['backend_ready'] else 'pending'}",
                f"- Frontend section: {'ready' if api_contract_status['frontend_ready'] else 'pending'}",
                next_gate_line,
            ]
        )

    if not backend_implementation_status["exists"]:
        lines.append(f"- {BACKEND_IMPLEMENTATION_DOCUMENT_ID}: not created yet")
    else:
        lines.extend(
            [
                f"### {BACKEND_IMPLEMENTATION_DOCUMENT_ID}",
                f"- Version: {backend_implementation_status['version']}",
                f"- Updated by: {backend_implementation_status['source_agent']}",
            ]
        )

    if not frontend_implementation_status["exists"]:
        lines.append(f"- {FRONTEND_IMPLEMENTATION_DOCUMENT_ID}: not created yet")
    else:
        lines.extend(
            [
                f"### {FRONTEND_IMPLEMENTATION_DOCUMENT_ID}",
                f"- Version: {frontend_implementation_status['version']}",
                f"- Updated by: {frontend_implementation_status['source_agent']}",
            ]
        )

    if not integration_review_status["exists"]:
        lines.append(f"- {INTEGRATION_REVIEW_DOCUMENT_ID}: not created yet")
    else:
        lines.extend(
            [
                f"### {INTEGRATION_REVIEW_DOCUMENT_ID}",
                f"- Version: {integration_review_status['version']}",
                f"- Updated by: {integration_review_status['source_agent']}",
            ]
        )

    lines.extend(["", "## Worker-Reported Artifacts", ""])
    if not reported_artifacts:
        lines.append("No worker-reported artifacts yet.")
    else:
        for artifact in reported_artifacts[:20]:
            lines.append(f"- {artifact}")
        if len(reported_artifacts) > 20:
            lines.append(f"- ... {len(reported_artifacts) - 20} more")

    lines.extend(["", "## Agentic Proposals", ""])
    if not agentic_proposals:
        lines.append("No worker-reported agentic proposals yet.")
    else:
        for proposal_path in agentic_proposals[:20]:
            lines.append(f"- {proposal_path}")
        if len(agentic_proposals) > 20:
            lines.append(f"- ... {len(agentic_proposals) - 20} more")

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
