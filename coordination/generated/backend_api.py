"""Generated backend API stub from the shared api-contract."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

API_CONTRACT_VERSION = "4"
SOURCE_TASK_ID = "task-000012"

TASK_POLLING_ROUTE = "/api/agents/{agent_id}/tasks"
TASK_UPDATE_ROUTE = "/api/tasks/{task_id}/updates"

def build_task_polling_path(agent_id: str, status: str = "todo", limit: int = 10) -> str:
    params = urlencode({"status": status, "limit": limit})
    return TASK_POLLING_ROUTE.format(agent_id=agent_id) + f"?{params}"

def build_task_update_payload(
    *,
    source_agent_id: str,
    status: str,
    summary: str,
    related_document_id: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "source_agent_id": source_agent_id,
        "status": status,
        "summary": summary,
    }
    if related_document_id:
        payload["related_document_id"] = related_document_id
    return payload

def build_task_update_response(message_id: str) -> dict[str, Any]:
    return {"message_id": message_id, "accepted": True}

if __name__ == "__main__":
    print(build_task_polling_path(agent_id="codex-backend"))
    print(build_task_update_payload(
        source_agent_id="codex-backend",
        status="done",
        summary="task completed",
        related_document_id="api-contract",
    ))
    print(build_task_update_response(message_id="msg-sample"))