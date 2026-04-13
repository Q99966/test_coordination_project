from __future__ import annotations

from db import get_document
from task_routing import (
    BACKEND_CONTRACT_ROUTE,
    BACKEND_IMPLEMENTATION_ROUTE,
    FRONTEND_AGENTIC_ROUTE,
    FRONTEND_STRUCTURED_CONTRACT_ROUTE,
    FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
)

from .constants import (
    API_CONTRACT_DOCUMENT_ID,
    DEFAULT_BLUEPRINT_NAME,
    FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
    VOICE_ASSISTANT_BACKEND_CONTRACT_TASK_TITLE,
    VOICE_ASSISTANT_BACKEND_IMPLEMENTATION_TASK_TITLE,
    VOICE_ASSISTANT_BLUEPRINT_NAME,
    VOICE_ASSISTANT_FRONTEND_CONTRACT_TASK_TITLE,
    VOICE_ASSISTANT_FRONTEND_CSS_TASK_TITLE,
    VOICE_ASSISTANT_FRONTEND_HTML_TASK_TITLE,
    VOICE_ASSISTANT_FRONTEND_IMPLEMENTATION_TASK_TITLE,
    VOICE_ASSISTANT_FRONTEND_JS_TASK_TITLE,
)


def project_brief_document_id(project_name: str) -> str:
    return f"{project_name}-project-brief"


def blueprint_search_text(*parts: str | None) -> str:
    return " ".join(part or "" for part in parts).strip().lower()


def infer_blueprint_name_from_text(text: str) -> str:
    normalized = text.lower()
    if any(marker in normalized for marker in ("voice assistant", "语音助手", "assistant client", "assistant service")):
        return VOICE_ASSISTANT_BLUEPRINT_NAME
    return DEFAULT_BLUEPRINT_NAME


def detect_project_blueprint(project_name: str, brief_content: str | None = None) -> str:
    if brief_content:
        return infer_blueprint_name_from_text(brief_content)

    brief = get_document(project_brief_document_id(project_name))
    if not brief:
        return DEFAULT_BLUEPRINT_NAME
    return infer_blueprint_name_from_text(brief.get("content") or "")


def is_voice_assistant_text(*parts: str | None) -> bool:
    return infer_blueprint_name_from_text(blueprint_search_text(*parts)) == VOICE_ASSISTANT_BLUEPRINT_NAME


def is_voice_assistant_task(task: dict) -> bool:
    return is_voice_assistant_text(
        task.get("title"),
        task.get("description"),
        task.get("related_document_id"),
    )


def build_initial_blueprint_tasks(project_name: str, document_id: str, blueprint_name: str) -> list[dict[str, object]]:
    if blueprint_name == VOICE_ASSISTANT_BLUEPRINT_NAME:
        return [
            {
                "title": VOICE_ASSISTANT_BACKEND_CONTRACT_TASK_TITLE,
                "route": BACKEND_CONTRACT_ROUTE,
                "assignee_agent_id": "codex-backend",
                "priority": 3,
                "description": (
                    f"Read `{document_id}` and draft the backend contract for the first iteration of {project_name}. "
                    "Define the minimal voice assistant service endpoints for session creation, sending user messages, "
                    "and listing the conversation history."
                ),
            }
        ]

    return [
        {
            "title": f"Draft backend contract for {project_name}",
            "route": BACKEND_CONTRACT_ROUTE,
            "assignee_agent_id": "codex-backend",
            "priority": 3,
            "description": (
                f"Read `{document_id}` and draft the backend contract for the first iteration of {project_name}. "
                "Identify the minimal service endpoints, request/response fields, and backend responsibilities."
            ),
        }
    ]


def task_titles(tasks: list[dict]) -> set[str]:
    return {str(task.get("title") or "") for task in tasks}


def build_blueprint_supervisor_tasks(
    *,
    project_name: str,
    blueprint_name: str,
    api_contract_status: dict[str, object],
    backend_implementation_status: dict[str, object],
    frontend_implementation_status: dict[str, object],
    tasks: list[dict],
) -> list[dict[str, object]]:
    existing_titles = task_titles(tasks)

    if blueprint_name != VOICE_ASSISTANT_BLUEPRINT_NAME:
        return []

    specs: list[dict[str, object]] = []

    if not api_contract_status["backend_ready"] and VOICE_ASSISTANT_BACKEND_CONTRACT_TASK_TITLE not in existing_titles:
        specs.append(
            {
                "title": VOICE_ASSISTANT_BACKEND_CONTRACT_TASK_TITLE,
                "route": BACKEND_CONTRACT_ROUTE,
                "task_type": "backend",
                "assignee_agent_id": "codex-backend",
                "priority": 3,
                "related_document_id": project_brief_document_id(project_name),
                "description": (
                    "Draft the backend portion of the shared api-contract for the voice assistant service. "
                    "Include session bootstrap, message submission, and transcript retrieval endpoints."
                ),
            }
        )

    if not api_contract_status["frontend_ready"] and VOICE_ASSISTANT_FRONTEND_CONTRACT_TASK_TITLE not in existing_titles:
        specs.append(
            {
                "title": VOICE_ASSISTANT_FRONTEND_CONTRACT_TASK_TITLE,
                "route": FRONTEND_STRUCTURED_CONTRACT_ROUTE,
                "task_type": "frontend",
                "assignee_agent_id": "gemini-frontend",
                "priority": 3,
                "related_document_id": API_CONTRACT_DOCUMENT_ID,
                "description": (
                    "Review the voice assistant frontend requirements in the shared api-contract. "
                    "Confirm the web UI and client SDK can create sessions, send messages, and render message history."
                ),
            }
        )

    if specs or not (api_contract_status["backend_ready"] and api_contract_status["frontend_ready"]):
        return specs

    if not backend_implementation_status["exists"] and VOICE_ASSISTANT_BACKEND_IMPLEMENTATION_TASK_TITLE not in existing_titles:
        specs.append(
            {
                "title": VOICE_ASSISTANT_BACKEND_IMPLEMENTATION_TASK_TITLE,
                "route": BACKEND_IMPLEMENTATION_ROUTE,
                "task_type": "backend",
                "assignee_agent_id": "codex-backend",
                "priority": 3,
                "related_document_id": API_CONTRACT_DOCUMENT_ID,
                "description": (
                    "Implement an executable voice assistant backend service at `generated/voice_assistant_service.py`. "
                    "The service should expose health, session creation, message send, and transcript list endpoints "
                    "using only the Python standard library."
                ),
            }
        )

    if not frontend_implementation_status["exists"] and VOICE_ASSISTANT_FRONTEND_IMPLEMENTATION_TASK_TITLE not in existing_titles:
        specs.append(
            {
                "title": VOICE_ASSISTANT_FRONTEND_IMPLEMENTATION_TASK_TITLE,
                "route": FRONTEND_STRUCTURED_IMPLEMENTATION_ROUTE,
                "task_type": "frontend",
                "assignee_agent_id": "gemini-frontend",
                "priority": 3,
                "related_document_id": API_CONTRACT_DOCUMENT_ID,
                "description": (
                    "Implement a reusable client SDK at `generated/src/client/VoiceAssistantClient.ts` that can "
                    "create sessions, send user messages, and fetch conversation history from the finalized api-contract."
                ),
            }
        )

    for title, description in (
        (
            VOICE_ASSISTANT_FRONTEND_HTML_TASK_TITLE,
            "Propose `frontend/index.html` for the voice assistant web app shell with transcript panel, composer, and status banner.",
        ),
        (
            VOICE_ASSISTANT_FRONTEND_CSS_TASK_TITLE,
            "Propose `frontend/styles/app.css` for the voice assistant web app with a readable two-pane chat layout and responsive controls.",
        ),
        (
            VOICE_ASSISTANT_FRONTEND_JS_TASK_TITLE,
            "Propose `frontend/js/app.js` that wires the voice assistant web app to the client SDK and supports session start, send message, and transcript refresh.",
        ),
    ):
        if title in existing_titles:
            continue
        specs.append(
            {
                "title": title,
                "route": FRONTEND_AGENTIC_ROUTE,
                "task_type": "frontend",
                "assignee_agent_id": "gemini-frontend",
                "priority": 4,
                "related_document_id": API_CONTRACT_DOCUMENT_ID,
                "description": description,
            }
        )

    return specs


def structured_frontend_output_hint(task: dict) -> tuple[str | None, str | None]:
    title = (task.get("title") or "").strip()

    if title == VOICE_ASSISTANT_FRONTEND_IMPLEMENTATION_TASK_TITLE:
        return (
            "generated/src/client/VoiceAssistantClient.ts",
            (
                "Generate a reusable TypeScript client with `createSession`, `sendUserMessage`, and "
                "`listMessages`. Use the code_artifact path above exactly."
            ),
        )

    if title == VOICE_ASSISTANT_FRONTEND_CONTRACT_TASK_TITLE:
        return (
            None,
            (
                "Update the shared api-contract frontend section for a voice assistant web UI and client SDK. "
                "Do not emit code unless the task explicitly requires it."
            ),
        )

    return None, None
