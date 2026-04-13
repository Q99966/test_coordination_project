from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

import psycopg

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config import settings
from coordination_core.constants import (  # noqa: E402
    AGENTIC_PROPOSAL_DIR,
    VOICE_ASSISTANT_BACKEND_CODE_ARTIFACT_PATH,
    VOICE_ASSISTANT_CLIENT_CODE_ARTIFACT_PATH,
)

DEFAULT_DB_NAME = "ai_collaboration_voice_assistant_smoke"
DEFAULT_PROJECT_NAME = "demo1"


SCHEMA_SQL = """
CREATE TABLE agents (
    id BIGSERIAL PRIMARY KEY,
    agent_id VARCHAR NOT NULL UNIQUE,
    name VARCHAR NOT NULL,
    platform VARCHAR NOT NULL,
    role VARCHAR NOT NULL,
    model VARCHAR,
    status VARCHAR NOT NULL DEFAULT 'idle',
    capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE documents (
    id BIGSERIAL PRIMARY KEY,
    document_id VARCHAR NOT NULL UNIQUE,
    project_name VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    document_type VARCHAR NOT NULL,
    storage_type VARCHAR NOT NULL DEFAULT 'db',
    path TEXT,
    content TEXT,
    content_hash VARCHAR,
    version INTEGER NOT NULL DEFAULT 1,
    source_agent_id BIGINT REFERENCES agents(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE tasks (
    id BIGSERIAL PRIMARY KEY,
    task_id VARCHAR NOT NULL UNIQUE,
    project_name VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    description TEXT,
    task_type VARCHAR NOT NULL,
    priority SMALLINT NOT NULL DEFAULT 5,
    creator_agent_id BIGINT REFERENCES agents(id),
    assignee_agent_id BIGINT REFERENCES agents(id),
    reviewer_agent_id BIGINT REFERENCES agents(id),
    related_document_id VARCHAR REFERENCES documents(document_id),
    parent_task_id BIGINT REFERENCES tasks(id),
    status VARCHAR NOT NULL DEFAULT 'todo',
    result_summary TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);

CREATE TABLE agent_messages (
    id BIGSERIAL PRIMARY KEY,
    message_id VARCHAR NOT NULL UNIQUE,
    session_id BIGINT,
    from_agent_id BIGINT REFERENCES agents(id),
    to_agent_id BIGINT REFERENCES agents(id),
    message_type VARCHAR NOT NULL,
    priority SMALLINT NOT NULL DEFAULT 5,
    title VARCHAR,
    content TEXT NOT NULL,
    content_format VARCHAR NOT NULL DEFAULT 'text',
    related_task_id BIGINT,
    related_document_id VARCHAR REFERENCES documents(document_id),
    parent_message_id VARCHAR REFERENCES agent_messages(message_id),
    correlation_id VARCHAR,
    status VARCHAR NOT NULL DEFAULT 'pending',
    requires_ack BOOLEAN NOT NULL DEFAULT FALSE,
    acked_at TIMESTAMPTZ,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    delivered_at TIMESTAMPTZ,
    processed_at TIMESTAMPTZ
);

CREATE INDEX idx_tasks_assignee_status ON tasks (assignee_agent_id, status, priority, created_at DESC);
CREATE INDEX idx_tasks_project_status ON tasks (project_name, status);
CREATE INDEX idx_documents_project_type ON documents (project_name, document_type);
CREATE INDEX idx_documents_updated_at ON documents (updated_at DESC);
CREATE INDEX idx_agent_messages_session_created ON agent_messages (session_id, created_at DESC);
CREATE INDEX idx_agent_messages_to_status_created ON agent_messages (to_agent_id, status, created_at DESC);
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create a fresh database and run a voice-assistant blueprint smoke test end-to-end."
    )
    parser.add_argument("--db-name", default=DEFAULT_DB_NAME)
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument(
        "--workspace",
        default=str(REPO_ROOT),
        help="Workspace path used by structured/agentic worker simulations.",
    )
    return parser.parse_args()


def env_for_db(db_name: str) -> dict[str, str]:
    env = dict(**__import__("os").environ)
    env["DB_NAME"] = db_name
    return env


def run_step(*cmd: str, db_name: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        list(cmd),
        cwd=REPO_ROOT,
        env=env_for_db(db_name),
        text=True,
        capture_output=True,
        check=True,
    )
    print(f"$ {' '.join(cmd)}")
    print(result.stdout.rstrip())
    if result.stderr.strip():
        print(result.stderr.rstrip())
    print()
    return result


def recreate_database(db_name: str) -> None:
    with psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname="postgres",
        user=settings.db_user,
        password=settings.db_password,
        autocommit=True,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {db_name}")
            cur.execute(f"CREATE DATABASE {db_name}")

    with psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=db_name,
        user=settings.db_user,
        password=settings.db_password,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
            cur.execute(
                """
                INSERT INTO agents (agent_id, name, platform, role, model, status, capabilities)
                VALUES
                ('codex-supervisor','Codex Supervisor','wsl','supervisor','gpt-5.4','idle','{}'::jsonb),
                ('codex-backend','Codex Backend','wsl','backend_engineer','gpt-5.4','idle','{}'::jsonb),
                ('gemini-frontend','Gemini Frontend','windows','frontend_engineer','gemini-cli','idle','{}'::jsonb)
                """
            )
        conn.commit()


def connect_db(db_name: str):
    return psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=db_name,
        user=settings.db_user,
        password=settings.db_password,
        row_factory=psycopg.rows.dict_row,
    )


def fetch_tasks(db_name: str, project_name: str) -> list[dict]:
    with connect_db(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    t.task_id,
                    t.project_name,
                    t.title,
                    t.description,
                    t.task_type,
                    t.priority,
                    t.status,
                    t.result_summary,
                    a.agent_id AS assignee_agent
                FROM tasks t
                LEFT JOIN agents a ON t.assignee_agent_id = a.id
                WHERE t.project_name = %s
                ORDER BY t.created_at ASC
                """,
                (project_name,),
            )
            return list(cur.fetchall())


def get_document_by_id(db_name: str, document_id: str) -> dict | None:
    with connect_db(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    d.document_id,
                    d.project_name,
                    d.title,
                    d.document_type,
                    d.content,
                    d.version
                FROM documents d
                WHERE d.document_id = %s
                  AND d.is_active = TRUE
                """,
                (document_id,),
            )
            return cur.fetchone()


def task_by_title(db_name: str, project_name: str, title: str) -> dict:
    for task in fetch_tasks(db_name, project_name):
        if task["title"] == title:
            return task
    raise RuntimeError(f"Task not found: {title}")


def write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build_contract_review_mock(task: dict, api_contract_content: str) -> dict:
    frontend_block = "\n".join(
        [
            "Updated by: gemini-frontend",
            f"Source task: {task['task_id']} | {task['title']}",
            "",
            "### Client Expectations",
            "- Frontend needs to start a session, submit user text, and render the transcript without page reloads.",
            "",
            "### Required Fields",
            "- `POST /api/sessions` should return `session_id` and `messages`.",
            "- `GET /api/sessions/{session_id}/messages` should return an ordered `messages` array.",
            "- `POST /api/sessions/{session_id}/messages` should accept `{text}` and return `{user_message, assistant_message, messages}`.",
            "- Every message item should include `id`, `role`, `text`, and `created_at`.",
            "",
            "### Review Notes",
            "- Validation errors should return a human-readable `message` field so the UI can surface them directly.",
            "- The prototype can use text-only messages; audio streaming can stay out of scope for the first slice.",
        ]
    )
    updated_contract = api_contract_content.replace(
        "<!-- BEGIN:frontend -->\n_Pending frontend review._\n<!-- END:frontend -->",
        f"<!-- BEGIN:frontend -->\n{frontend_block}\n<!-- END:frontend -->",
    ).replace(
        "- Frontend section: pending",
        "- Frontend section: ready",
    ).replace(
        "- Supervisor can seed implementation tasks: no",
        "- Supervisor can seed implementation tasks: yes",
    )
    return {
        "title": "Voice assistant frontend contract review completed",
        "status": "done",
        "summary": "Reviewed the frontend requirements for session start, message submission, and transcript rendering.",
        "related_document_id": "api-contract",
        "document": {
            "document_id": "api-contract",
            "document_type": "api_contract",
            "document_title": "Shared API Contract",
            "document_content": updated_contract,
        },
        "code_artifact": {"code_path": "", "code_content": ""},
    }


def build_client_sdk_mock(task: dict) -> dict:
    return {
        "title": "Voice assistant client SDK implemented",
        "status": "done",
        "summary": "Implemented a reusable voice assistant client SDK for session creation, message send, and transcript refresh.",
        "related_document_id": "frontend-implementation-plan",
        "document": {
            "document_id": "frontend-implementation-plan",
            "document_type": "design",
            "document_title": "Frontend Implementation Plan",
            "document_content": "\n".join(
                [
                    "# Frontend Implementation Plan",
                    "",
                    f"Source task: {task['task_id']} | {task['title']}",
                    "Based on api-contract version: 3",
                    "",
                    "## Implementation Scope",
                    "",
                    "- Build a reusable client SDK for the voice assistant web UI or desktop shell.",
                    "- Cover session start, message send, and transcript refresh flows.",
                    "",
                    "## Generated Artifact",
                    "",
                    "- `generated/src/client/VoiceAssistantClient.ts`",
                ]
            ),
        },
        "code_artifact": {
            "code_path": "generated/src/client/VoiceAssistantClient.ts",
            "code_content": "\n".join(
                [
                    "export interface AssistantMessage {",
                    "  id: string;",
                    "  role: 'user' | 'assistant';",
                    "  text: string;",
                    "  created_at: string;",
                    "}",
                    "",
                    "export interface SessionResponse {",
                    "  session_id: string;",
                    "  messages: AssistantMessage[];",
                    "}",
                    "",
                    "export interface MessageExchangeResponse {",
                    "  user_message: AssistantMessage;",
                    "  assistant_message: AssistantMessage;",
                    "  messages: AssistantMessage[];",
                    "}",
                    "",
                    "export class VoiceAssistantClient {",
                    "  constructor(private readonly baseUrl: string) {}",
                    "",
                    "  async createSession(): Promise<SessionResponse> {",
                    "    const response = await fetch(`${this.baseUrl}/api/sessions`, { method: 'POST' });",
                    "    if (!response.ok) throw new Error(`createSession failed: ${response.status}`);",
                    "    return (await response.json()) as SessionResponse;",
                    "  }",
                    "",
                    "  async listMessages(sessionId: string): Promise<SessionResponse> {",
                    "    const response = await fetch(`${this.baseUrl}/api/sessions/${sessionId}/messages`);",
                    "    if (!response.ok) throw new Error(`listMessages failed: ${response.status}`);",
                    "    return (await response.json()) as SessionResponse;",
                    "  }",
                    "",
                    "  async sendUserMessage(sessionId: string, text: string): Promise<MessageExchangeResponse> {",
                    "    const response = await fetch(`${this.baseUrl}/api/sessions/${sessionId}/messages`, {",
                    "      method: 'POST',",
                    "      headers: { 'Content-Type': 'application/json' },",
                    "      body: JSON.stringify({ text }),",
                    "    });",
                    "    if (!response.ok) throw new Error(`sendUserMessage failed: ${response.status}`);",
                    "    return (await response.json()) as MessageExchangeResponse;",
                    "  }",
                    "}",
                ]
            ),
        },
    }


def build_agentic_mock(task: dict, *, code_path: str, code_content: str, summary: str) -> dict:
    return {
        "title": task["title"],
        "status": "done",
        "summary": summary,
        "related_document_id": "frontend-agentic-handoff",
        "document": {
            "document_id": "frontend-agentic-handoff",
            "document_type": "design",
            "document_title": "Frontend Agentic Handoff",
            "document_content": "\n".join(
                [
                    "# Frontend Agentic Handoff",
                    "",
                    f"- Last completed task: {task['task_id']} | {task['title']}",
                    f"- Summary: {summary}",
                ]
            ),
        },
        "code_artifact": {
            "code_path": code_path,
            "code_content": code_content,
        },
    }


def ensure_clean_artifact_targets() -> None:
    for path in (
        VOICE_ASSISTANT_BACKEND_CODE_ARTIFACT_PATH,
        VOICE_ASSISTANT_CLIENT_CODE_ARTIFACT_PATH,
        AGENTIC_PROPOSAL_DIR / "frontend" / "index.html",
        AGENTIC_PROPOSAL_DIR / "frontend" / "styles" / "app.css",
        AGENTIC_PROPOSAL_DIR / "frontend" / "js" / "app.js",
    ):
        if path.exists():
            path.unlink()
    generated_src = VOICE_ASSISTANT_CLIENT_CODE_ARTIFACT_PATH.parent
    if generated_src.exists() and not any(generated_src.iterdir()):
        generated_src.rmdir()


def verify_final_state(db_name: str, project_name: str) -> None:
    required_titles = {
        "Draft voice assistant backend contract",
        "Review voice assistant frontend contract",
        "Implement voice assistant backend service",
        "Implement voice assistant client SDK",
        "Propose voice assistant frontend HTML shell",
        "Propose voice assistant frontend CSS file only",
        "Propose voice assistant frontend JS behavior file only",
    }
    tasks = fetch_tasks(db_name, project_name)
    got = {task["title"]: task["status"] for task in tasks}
    missing = sorted(title for title in required_titles if got.get(title) != "done")
    if missing:
        raise RuntimeError(f"Smoke test incomplete. Tasks not done: {missing}")

    required_documents = [
        "demo1-project-brief",
        "api-contract",
        "backend-implementation-plan",
        "frontend-implementation-plan",
        "frontend-agentic-handoff",
        "integration-review-package",
        "project-sync-summary",
    ]
    missing_docs = [doc_id for doc_id in required_documents if not get_document_by_id(db_name, doc_id)]
    if missing_docs:
        raise RuntimeError(f"Smoke test incomplete. Missing documents: {missing_docs}")

    required_files = [
        REPO_ROOT / VOICE_ASSISTANT_BACKEND_CODE_ARTIFACT_PATH,
        REPO_ROOT / VOICE_ASSISTANT_CLIENT_CODE_ARTIFACT_PATH,
        REPO_ROOT / AGENTIC_PROPOSAL_DIR / "frontend" / "index.html",
        REPO_ROOT / AGENTIC_PROPOSAL_DIR / "frontend" / "styles" / "app.css",
        REPO_ROOT / AGENTIC_PROPOSAL_DIR / "frontend" / "js" / "app.js",
    ]
    missing_files = [str(path) for path in required_files if not path.exists()]
    if missing_files:
        raise RuntimeError(f"Smoke test incomplete. Missing artifacts: {missing_files}")

    print("Final tasks:")
    for task in tasks:
        print(f"  {task['task_id']} | {task['status']} | {task['title']}")
    print("\nArtifacts:")
    for path in required_files:
        print(f"  {path}")


def main() -> None:
    args = parse_args()
    workspace = Path(args.workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    ensure_clean_artifact_targets()
    recreate_database(args.db_name)

    run_step(
        sys.executable,
        "seed_project_brief.py",
        "--project-name",
        args.project_name,
        "--brief-text",
        "语音助手，需要一个客户端、一个前端和一个服务端。先做最小可运行原型。",
        db_name=args.db_name,
    )

    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)
    run_step(sys.executable, "worker.py", "codex-backend", "--project-name", args.project_name, db_name=args.db_name)
    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)
    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)

    frontend_contract_task = task_by_title(args.db_name, args.project_name, "Review voice assistant frontend contract")
    contract_mock_path = write_json(
        Path("/tmp/voice_assistant_contract_review.json"),
        build_contract_review_mock(frontend_contract_task, get_document_by_id(args.db_name, "api-contract")["content"]),
    )
    run_step(
        sys.executable,
        "gemini_worker.py",
        "--project-name",
        args.project_name,
        "--agent-id",
        "gemini-frontend",
        "--workspace",
        str(workspace),
        "--mock-response-file",
        str(contract_mock_path),
        db_name=args.db_name,
    )

    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)
    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)
    run_step(sys.executable, "worker.py", "codex-backend", "--project-name", args.project_name, db_name=args.db_name)

    client_sdk_task = task_by_title(args.db_name, args.project_name, "Implement voice assistant client SDK")
    client_mock_path = write_json(Path("/tmp/voice_assistant_client_sdk.json"), build_client_sdk_mock(client_sdk_task))
    run_step(
        sys.executable,
        "gemini_worker.py",
        "--project-name",
        args.project_name,
        "--agent-id",
        "gemini-frontend",
        "--workspace",
        str(workspace),
        "--mock-response-file",
        str(client_mock_path),
        "--limit",
        "1",
        db_name=args.db_name,
    )

    agentic_specs = [
        (
            "Propose voice assistant frontend HTML shell",
            "frontend/index.html",
            "\n".join(
                [
                    "<!DOCTYPE html>",
                    '<html lang="en">',
                    "<head>",
                    '  <meta charset="UTF-8">',
                    '  <meta name="viewport" content="width=device-width, initial-scale=1">',
                    "  <title>Voice Assistant</title>",
                    '  <link rel="stylesheet" href="./styles/app.css">',
                    "</head>",
                    "<body>",
                    '  <main class="app-shell">',
                    '    <header class="hero"><p class="eyebrow">Voice Assistant Demo</p><h1>Talk to the prototype assistant</h1><p class="status" id="status-banner">Idle</p></header>',
                    '    <section class="conversation"><div id="transcript" class="transcript"></div><form id="composer" class="composer"><textarea id="message-input" placeholder="Type a message..."></textarea><div class="actions"><button type="button" id="new-session-btn">New Session</button><button type="submit" id="send-btn">Send</button></div></form></section>',
                    '    <script type="module" src="./js/app.js"></script>',
                    "  </main>",
                    "</body>",
                    "</html>",
                ]
            ),
            "Proposed the HTML shell for the voice assistant web app.",
        ),
        (
            "Propose voice assistant frontend CSS file only",
            "frontend/styles/app.css",
            "\n".join(
                [
                    ":root {",
                    "  --bg: #f4efe6;",
                    "  --surface: #fffdf9;",
                    "  --border: #d9cbb6;",
                    "  --text: #1f2933;",
                    "  --accent: #ad6c2f;",
                    "}",
                    "body { margin: 0; font-family: 'Segoe UI', sans-serif; background: radial-gradient(circle at top, #fff8ee, var(--bg)); color: var(--text); }",
                    ".app-shell { max-width: 960px; margin: 0 auto; padding: 32px 20px 48px; }",
                    ".transcript { min-height: 320px; background: var(--surface); border: 1px solid var(--border); border-radius: 18px; padding: 18px; margin-bottom: 16px; }",
                    ".composer textarea { width: 100%; min-height: 120px; border-radius: 14px; border: 1px solid var(--border); padding: 14px; }",
                    ".actions { display: flex; gap: 12px; justify-content: flex-end; margin-top: 12px; }",
                    "button { border: none; border-radius: 999px; padding: 10px 18px; background: var(--accent); color: white; }",
                ]
            ),
            "Proposed the CSS layout for the voice assistant web app.",
        ),
        (
            "Propose voice assistant frontend JS behavior file only",
            "frontend/js/app.js",
            "\n".join(
                [
                    'import { VoiceAssistantClient } from "../../generated/src/client/VoiceAssistantClient.ts";',
                    "",
                    'const client = new VoiceAssistantClient("http://127.0.0.1:8010");',
                    'const transcript = document.getElementById("transcript");',
                    'const statusBanner = document.getElementById("status-banner");',
                    'const input = document.getElementById("message-input");',
                    'const composer = document.getElementById("composer");',
                    'const newSessionButton = document.getElementById("new-session-btn");',
                    "",
                    "let currentSessionId = null;",
                    "",
                    "function renderMessages(messages) {",
                    '  transcript.innerHTML = messages.map((message) => `<article><strong>${message.role}</strong><p>${message.text}</p></article>`).join("");',
                    "}",
                    "",
                    "async function ensureSession() {",
                    "  if (currentSessionId) return currentSessionId;",
                    '  statusBanner.textContent = "Starting session...";',
                    "  const session = await client.createSession();",
                    "  currentSessionId = session.session_id;",
                    "  renderMessages(session.messages);",
                    '  statusBanner.textContent = `Session ${currentSessionId}`;',
                    "  return currentSessionId;",
                    "}",
                    "",
                    'newSessionButton.addEventListener("click", async () => { currentSessionId = null; await ensureSession(); });',
                    'composer.addEventListener("submit", async (event) => {',
                    "  event.preventDefault();",
                    "  const text = input.value.trim();",
                    "  if (!text) return;",
                    "  const sessionId = await ensureSession();",
                    '  statusBanner.textContent = "Sending...";',
                    "  const exchange = await client.sendUserMessage(sessionId, text);",
                    '  input.value = "";',
                    "  renderMessages(exchange.messages);",
                    '  statusBanner.textContent = `Session ${sessionId}`;',
                    "});",
                ]
            ),
            "Proposed the browser behavior for the voice assistant web app.",
        ),
    ]

    for title, code_path, code_content, summary in agentic_specs:
        task = task_by_title(args.db_name, args.project_name, title)
        mock_path = write_json(
            Path(f"/tmp/{task['task_id']}.json"),
            build_agentic_mock(task, code_path=code_path, code_content=code_content, summary=summary),
        )
        run_step(
            sys.executable,
            "gemini_agentic_worker.py",
            "--project-name",
            args.project_name,
            "--agent-id",
            "gemini-frontend",
            "--workspace",
            str(workspace),
            "--mock-response-file",
            str(mock_path),
            "--limit",
            "1",
            db_name=args.db_name,
        )

    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)
    run_step(sys.executable, "supervisor.py", "--project-name", args.project_name, db_name=args.db_name)

    verify_final_state(args.db_name, args.project_name)


if __name__ == "__main__":
    main()
