from __future__ import annotations

from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, urlparse
import uuid

from db import (
    create_task,
    fetch_next_task_number,
    fetch_project_tasks,
    fetch_recent_task_updates,
    get_task,
    insert_reply_message,
    mark_message_processed,
    update_task_status,
)
from generated.backend_api import build_task_update_response
from task_routing import FRONTEND_AGENTIC_ROUTE, db_task_type_for_route, embed_route_in_description, frontend_execution_mode


HOST = "127.0.0.1"
PORT = 8765
PROJECT_ROOT = Path(__file__).resolve().parent
DEMO_HTML_PATH = PROJECT_ROOT / "demo_frontend.html"
DEMO_PROJECT_NAME = "runtime-demo"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_task(task: dict[str, Any]) -> dict[str, Any]:
    return {
        "task_id": task["task_id"],
        "project_name": task.get("project_name"),
        "title": task["title"],
        "description": task["description"],
        "priority": task["priority"],
        "task_type": task["task_type"],
        "execution_mode": frontend_execution_mode(task) if task.get("assignee_agent") == "gemini-frontend" else "n/a",
        "related_document_id": task.get("related_document_id"),
        "status": task["status"],
        "assignee_agent_id": task.get("assignee_agent"),
    }


def ensure_demo_tasks() -> None:
    existing_tasks = fetch_project_tasks(DEMO_PROJECT_NAME, limit=20)
    if existing_tasks:
        return

    next_num = fetch_next_task_number()
    task_specs = [
        {
            "title": "Review backend polling response shape",
            "description": "Verify that polling returns fields required by the shared API contract.",
            "task_type": "backend",
            "priority": 2,
            "assignee_agent_id": "codex-backend",
            "reviewer_agent_id": "codex-supervisor",
            "related_document_id": "api-contract",
            "initial_status": "todo",
        },
        {
            "title": "Review frontend task update acknowledgement flow",
            "description": embed_route_in_description(
                "Confirm the client surfaces message_id after posting task updates.",
                "frontend_structured_contract",
            ),
            "task_type": "frontend",
            "priority": 2,
            "assignee_agent_id": "gemini-frontend",
            "reviewer_agent_id": "codex-supervisor",
            "related_document_id": "api-contract",
            "initial_status": "todo",
        },
        {
            "title": "Verify integration review package handoff",
            "description": "Ensure the final package reflects generated code artifacts.",
            "task_type": "review",
            "priority": 3,
            "assignee_agent_id": "codex-supervisor",
            "reviewer_agent_id": "codex-supervisor",
            "related_document_id": "integration-review-package",
            "initial_status": "doing",
        },
    ]

    for index, spec in enumerate(task_specs):
        task_id = f"task-{next_num + index:06d}"
        create_task(
            task_id=task_id,
            project_name=DEMO_PROJECT_NAME,
            title=spec["title"],
            description=spec["description"],
            task_type=spec["task_type"],
            priority=spec["priority"],
            creator_agent_id="codex-supervisor",
            assignee_agent_id=spec["assignee_agent_id"],
            reviewer_agent_id=spec["reviewer_agent_id"],
            related_document_id=spec["related_document_id"],
        )
        if spec["initial_status"] != "todo":
            update_task_status(
                task_id,
                status=spec["initial_status"],
                result_summary="Seeded as an active review task for the runtime demo.",
            )


def seed_demo_agentic_task() -> dict[str, Any]:
    ensure_demo_tasks()
    existing_tasks = fetch_project_tasks(DEMO_PROJECT_NAME, limit=50)
    for task in existing_tasks:
        if frontend_execution_mode(task) == "agentic" and task.get("status") in {"todo", "doing", "blocked", "review"}:
            return task

    task_id = f"task-{fetch_next_task_number():06d}"
    create_task(
        task_id=task_id,
        project_name=DEMO_PROJECT_NAME,
        title="Refactor dashboard UI across multiple files",
        description=embed_route_in_description(
            (
                "Explore the frontend workspace, inspect existing demo files, and propose a multi-file UI refactor. "
                "This task is intentionally marked agentic and should be rejected by the structured Windows Gemini worker."
            ),
            FRONTEND_AGENTIC_ROUTE,
        ),
        task_type=db_task_type_for_route(FRONTEND_AGENTIC_ROUTE),
        priority=4,
        creator_agent_id="codex-supervisor",
        assignee_agent_id="gemini-frontend",
        reviewer_agent_id="codex-supervisor",
        related_document_id="api-contract",
    )
    return get_task(task_id) or {"task_id": task_id}


def fetch_demo_tasks() -> list[dict[str, Any]]:
    ensure_demo_tasks()
    return fetch_project_tasks(DEMO_PROJECT_NAME, limit=20)


def fetch_demo_updates() -> list[dict[str, Any]]:
    ensure_demo_tasks()
    return fetch_recent_task_updates(DEMO_PROJECT_NAME, limit=20)


def create_task_update_message(task: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    message_id = f"demo-msg-{uuid.uuid4().hex[:8]}"
    summary = payload["summary"]
    content = (
        f"[{payload['source_agent_id']}] updated demo task.\n\n"
        f"Task ID: {task['task_id']}\n"
        f"Title: {task['title']}\n"
        f"Status: {payload['status']}\n"
        f"Summary: {summary}\n"
    )
    insert_reply_message(
        message_id=message_id,
        from_agent_id=payload["source_agent_id"],
        to_agent_id="codex-supervisor",
        message_type="task_update",
        title=f"Demo task updated: {task['title']}",
        content=content,
        correlation_id=task["task_id"],
        related_document_id=payload.get("related_document_id") or task.get("related_document_id"),
        priority=5,
    )
    mark_message_processed(message_id)
    return {
        "message_id": message_id,
        "task_id": task["task_id"],
        "source_agent_id": payload["source_agent_id"],
        "status": payload["status"],
        "summary": summary,
        "related_document_id": payload.get("related_document_id") or task.get("related_document_id"),
        "created_at": utc_now(),
    }


class DemoRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/demo"}:
            self._send_html(DEMO_HTML_PATH.read_text(encoding="utf-8"))
            return

        if parsed.path == "/api/demo/state":
            self._send_json(
                HTTPStatus.OK,
                {
                    "tasks": [normalize_task(task) for task in fetch_demo_tasks()],
                    "updates": fetch_demo_updates(),
                },
            )
            return

        agent_match = re.fullmatch(r"/api/agents/(?P<agent_id>[^/]+)/tasks", parsed.path)
        if agent_match:
            query = parse_qs(parsed.query)
            agent_id = agent_match.group("agent_id")
            status = query.get("status", ["todo"])[0]
            limit = int(query.get("limit", ["10"])[0])
            filtered = [
                normalize_task(task)
                for task in fetch_demo_tasks()
                if task["assignee_agent"] == agent_id and task["status"] == status
            ]
            self._send_json(HTTPStatus.OK, filtered[:limit])
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/demo/seed-agentic-task":
            task = seed_demo_agentic_task()
            self._send_json(HTTPStatus.OK, {"task": normalize_task(task)})
            return

        update_match = re.fullmatch(r"/api/tasks/(?P<task_id>[^/]+)/updates", parsed.path)
        if not update_match:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return

        task_id = update_match.group("task_id")
        ensure_demo_tasks()
        task = get_task(task_id)
        if not task or task.get("project_name") != DEMO_PROJECT_NAME:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"task not found: {task_id}"})
            return

        payload = self._read_json()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid json body"})
            return

        missing_fields = [
            key for key in ("source_agent_id", "status", "summary") if key not in payload or not payload[key]
        ]
        if missing_fields:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"missing required fields: {', '.join(missing_fields)}"},
            )
            return

        update_task_status(
            task_id,
            status=payload["status"],
            result_summary=payload["summary"],
        )
        update_message = create_task_update_message(task, payload)

        response_payload = build_task_update_response(message_id=update_message["message_id"])
        response_payload["task_status"] = payload["status"]
        self._send_json(HTTPStatus.OK, response_payload)

    def log_message(self, format: str, *args: Any) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{timestamp}] {self.address_string()} - {format % args}")

    def _read_json(self) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length)
        try:
            return json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            return None

    def _send_html(self, content: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        encoded = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        encoded = json.dumps(
            payload,
            ensure_ascii=True,
            indent=2,
            default=lambda value: value.isoformat() if hasattr(value, "isoformat") else str(value),
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def run() -> None:
    ensure_demo_tasks()
    server = ThreadingHTTPServer((HOST, PORT), DemoRequestHandler)
    print(f"Demo server running at http://{HOST}:{PORT}")
    print(f"Open http://{HOST}:{PORT}/demo in a browser.")
    print(f"Backing project: {DEMO_PROJECT_NAME}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping demo server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    run()
