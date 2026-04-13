from __future__ import annotations

from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    BACKEND_IMPLEMENTATION_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
    detect_route,
)

from .constants import API_CONTRACT_DOCUMENT_ID
from .project_blueprints import is_voice_assistant_task

# These helpers keep task-title heuristics out of entry scripts. They are still
# string-based today, but isolating them makes later migration to richer task
# metadata straightforward.

def is_api_contract_task(task: dict) -> bool:
    route = detect_route(task)
    if route in {BACKEND_CONTRACT_ROUTE, FRONTEND_STRUCTURED_CONTRACT_ROUTE}:
        return True

    related_document_id = (task.get("related_document_id") or "").strip().lower()
    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            related_document_id,
        ]
    ).lower()
    mentions_contract = (
        related_document_id == API_CONTRACT_DOCUMENT_ID
        or "api contract" in searchable_text
        or "api-contract" in searchable_text
    )
    is_followup_implementation = any(
        marker in searchable_text
        for marker in (
            "endpoints from shared api contract",
            "client from shared api contract",
            "using the finalized shared api-contract",
            "against the finalized shared api-contract",
        )
    )
    is_contract_authoring = any(
        marker in searchable_text
        for marker in ("draft", "review", "update", "section")
    )
    return mentions_contract and is_contract_authoring and not is_followup_implementation


def is_backend_implementation_task(task: dict) -> bool:
    route = detect_route(task)
    if route == BACKEND_IMPLEMENTATION_ROUTE:
        return True

    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).lower()
    return "backend endpoints from shared api contract" in searchable_text


def is_frontend_implementation_task(task: dict) -> bool:
    route = detect_route(task)
    if route == FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE:
        return True

    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).lower()
    return "frontend client from shared api contract" in searchable_text


def is_notes_app_task(task: dict) -> bool:
    searchable_text = " ".join(
        [
            task.get("title") or "",
            task.get("description") or "",
            task.get("related_document_id") or "",
        ]
    ).lower()
    return "notes app" in searchable_text or "/api/notes" in searchable_text


__all__ = [
    "is_api_contract_task",
    "is_backend_implementation_task",
    "is_frontend_implementation_task",
    "is_notes_app_task",
    "is_voice_assistant_task",
]
