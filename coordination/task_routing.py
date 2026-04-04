from __future__ import annotations

BACKEND_CONTRACT_ROUTE = "backend_contract"
BACKEND_IMPLEMENTATION_ROUTE = "backend_implementation"
FRONTEND_STRUCTURED_CONTRACT_ROUTE = "frontend_structured_contract"
FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE = "frontend_structured_implementation"
FRONTEND_AGENTIC_ROUTE = "frontend_agentic"
FRONTEND_AGENTIC_FOLLOWUP_SUFFIX = "[agentic follow-up]"

LEGACY_DB_TASK_TYPE_BY_ROUTE = {
    BACKEND_CONTRACT_ROUTE: "backend",
    BACKEND_IMPLEMENTATION_ROUTE: "backend",
    FRONTEND_STRUCTURED_CONTRACT_ROUTE: "frontend",
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE: "frontend",
    FRONTEND_AGENTIC_ROUTE: "frontend",
}

STRUCTURED_FRONTEND_ROUTES = {
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
}


def task_search_text(task: dict) -> str:
    return " ".join(
        [
            task.get("task_type") or "",
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).strip().lower()


def route_marker(route: str) -> str:
    return f"[route:{route}]"


def embed_route_in_description(description: str, route: str) -> str:
    marker = route_marker(route)
    if marker in description:
        return description
    if not description:
        return marker
    return f"{marker}\n{description}"


def detect_route(task: dict) -> str | None:
    text = task_search_text(task)
    for route in LEGACY_DB_TASK_TYPE_BY_ROUTE:
        if route_marker(route) in text:
            return route
    return None


def db_task_type_for_route(route: str) -> str:
    return LEGACY_DB_TASK_TYPE_BY_ROUTE[route]


def frontend_execution_mode(task: dict) -> str:
    route = detect_route(task)
    task_type = (task.get("task_type") or "").strip().lower()
    text = task_search_text(task)

    if route == FRONTEND_AGENTIC_ROUTE:
        return "agentic"

    if route in STRUCTURED_FRONTEND_ROUTES:
        return "structured"

    if "agentic" in text:
        return "agentic"

    if task_type in {"frontend", "frontend_review", "frontend_contract_review", "frontend_implementation"}:
        return "structured"

    if any(
        marker in text
        for marker in (
            "api contract",
            "api-contract",
            "review",
            "handoff",
            "summary",
            "generated/frontend_client.ts",
            "frontend client behavior against the finalized shared api-contract",
        )
    ):
        return "structured"

    return "agentic"


def is_structured_frontend_task(task: dict) -> bool:
    return frontend_execution_mode(task) == "structured"


def extract_source_task_id(task: dict) -> str | None:
    description = task.get("description") or ""
    for raw_line in description.splitlines():
        line = raw_line.strip()
        if not line.startswith("Source task:"):
            continue
        candidate = line[len("Source task:") :].strip()
        return candidate or None
    return None


def is_agentic_followup_task(task: dict) -> bool:
    if detect_route(task) != FRONTEND_AGENTIC_ROUTE:
        return False
    if FRONTEND_AGENTIC_FOLLOWUP_SUFFIX in (task.get("title") or ""):
        return True
    return extract_source_task_id(task) is not None


def should_agentic_worker_process(task: dict, all_tasks: list[dict]) -> bool:
    if detect_route(task) != FRONTEND_AGENTIC_ROUTE:
        return False
    if is_agentic_followup_task(task):
        return True

    task_id = task.get("task_id")
    for candidate in all_tasks:
        if candidate.get("task_id") == task_id:
            continue
        if extract_source_task_id(candidate) != task_id:
            continue
        if detect_route(candidate) != FRONTEND_AGENTIC_ROUTE:
            continue
        return False
    return True
