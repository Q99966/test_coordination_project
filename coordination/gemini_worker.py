from __future__ import annotations

import argparse
import base64
from datetime import datetime
import json
from pathlib import Path
import shlex
import subprocess
import textwrap
import time
import uuid

from db import (
    fetch_todo_tasks,
    get_agent_by_agent_id,
    get_document,
    get_startup_resume,
    insert_reply_message,
    mark_task_blocked,
    mark_task_doing,
    mark_task_done,
    update_document_with_lock,
)
from task_routing import frontend_execution_mode, is_structured_frontend_task


DEFAULT_AGENT_ID = "gemini-frontend"
DEFAULT_PROJECT_NAME = "voice-assistant"
RUNTIME_DIR = Path(__file__).resolve().parent / "runtime" / "gemini_worker"
ALLOWED_DOCUMENT_TYPES = {
    "startup_resume",
    "spec",
    "api_contract",
    "task_note",
    "design",
    "sync_summary",
    "decision_log",
    "changelog",
}
DOCUMENT_TYPE_ALIASES = {
    "markdown": "design",
    "md": "design",
    "note": "task_note",
    "notes": "task_note",
    "contract": "api_contract",
    "api-contract": "api_contract",
    "api contract": "api_contract",
    "summary": "sync_summary",
    "decision": "decision_log",
    "log": "decision_log",
}


def generate_message_id() -> str:
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:6]
    return f"msg-{now}-{short}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Windows-side Gemini CLI adapter for the shared PostgreSQL task protocol."
    )
    parser.add_argument("--agent-id", default=DEFAULT_AGENT_ID)
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--command-template",
        default=(
            'gemini -p "Use the stdin content as the full task context. '
            'Return JSON only. Do not use any tools." --output-format text --approval-mode plan'
        ),
        help=(
            "Shell command template used to invoke Gemini CLI. "
            "Available placeholders: {prompt_file}, {task_id}, {agent_id}, {workspace}. "
            "The full prompt content is always sent on stdin."
        ),
    )
    parser.add_argument(
        "--command-template-b64",
        help="Base64-encoded shell command template. Overrides --command-template when provided.",
    )
    parser.add_argument(
        "--workspace",
        default=str(Path(__file__).resolve().parent),
        help="Workspace path visible to the Gemini CLI process.",
    )
    parser.add_argument(
        "--mock-response-file",
        help="Optional local file used instead of invoking Gemini CLI. Useful for testing the adapter.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=int,
        default=0,
        help="If greater than zero, keep polling for new tasks every N seconds.",
    )
    return parser.parse_args()


def write_runtime_file(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def resolve_command_template(args: argparse.Namespace) -> str:
    if args.command_template_b64:
        return base64.b64decode(args.command_template_b64.encode("ascii")).decode("utf-8")
    return args.command_template


def normalize_document_type(
    requested_type: str,
    existing_document: dict | None,
    fallback_related_document_id: str | None,
) -> str:
    normalized = (requested_type or "").strip().lower()
    if existing_document and existing_document.get("document_type"):
        existing_type = str(existing_document["document_type"])
        if existing_type in ALLOWED_DOCUMENT_TYPES:
            return existing_type
    if normalized in ALLOWED_DOCUMENT_TYPES:
        return normalized
    if normalized in DOCUMENT_TYPE_ALIASES:
        return DOCUMENT_TYPE_ALIASES[normalized]
    if (fallback_related_document_id or "").strip().lower() == "api-contract":
        return "api_contract"
    return "design"


def format_related_document(task: dict) -> str:
    related_document_id = task.get("related_document_id")
    if not related_document_id:
        return "No related document."

    document = get_document(related_document_id)
    if not document:
        return f"Related document `{related_document_id}` was referenced but not found."

    return "\n".join(
        [
            f"Related document id: {document['document_id']}",
            f"Title: {document['title']}",
            f"Version: {document['version']}",
            "",
            document.get("content") or "",
        ]
    )


def build_prompt(agent_id: str, task: dict, resume: dict | None) -> str:
    resume_content = resume["content"] if resume else "No startup resume found."
    related_document_content = format_related_document(task)
    execution_mode = frontend_execution_mode(task)
    return textwrap.dedent(
        f"""
        You are the Windows-side Gemini CLI worker for the shared AI coordination system.

        Agent id: {agent_id}
        Project: {task.get("project_name")}
        Task id: {task["task_id"]}
        Title: {task["title"]}
        Description: {task.get("description") or ""}
        Priority: {task.get("priority")}
        Task type: {task.get("task_type")}
        Execution mode: {execution_mode}
        Related document id: {task.get("related_document_id") or "none"}

        Startup resume:
        {resume_content}

        Related document context:
        {related_document_content}

        Respond in JSON only. Do not add any prose before or after the JSON object.
        Do not use tools. Do not inspect files. Do not claim to have searched, read, edited, or executed anything.
        Use only the task fields, startup resume, and related document context included in this prompt.
        If the task asks for code, generate the code directly inside code_artifact.code_content.

        Use this exact schema:
        {{
          "title": "<short reply title>",
          "status": "done|blocked|review",
          "summary": "<one-line summary>",
          "related_document_id": "<document id or empty string>",
          "document": {{
            "document_id": "<document id or empty string>",
            "document_type": "<document type or empty string>",
            "document_title": "<document title or empty string>",
            "document_content": "<markdown content or empty string>"
          }},
          "code_artifact": {{
            "code_path": "<repo-relative path or empty string>",
            "code_content": "<file content or empty string>"
          }}
        }}

        Rules:
        - If you update a shared document, fill document.*.
        - If you generate code or a patch-like artifact, fill code_artifact.*.
        - Keep STATUS truthful. Use blocked if you cannot safely complete the task.
        - SUMMARY should be concise and suitable for a task_update message.
        - If you cannot follow the JSON schema exactly, return a blocked result in the same JSON schema.

        Legacy fallback format is accepted by the adapter, but you should not use it unless absolutely necessary:
        TITLE: <short reply title>
        STATUS: done | blocked | review
        SUMMARY: <one-line summary>
        RELATED_DOCUMENT_ID: <document id or blank>
        DOCUMENT_ID: <document id or blank>
        DOCUMENT_TYPE: <document type or blank>
        DOCUMENT_TITLE: <document title or blank>
        DOCUMENT_CONTENT:
        <optional markdown content>
        END_DOCUMENT_CONTENT
        CODE_PATH: <repo-relative path or blank>
        CODE_CONTENT:
        <optional file content>
        END_CODE_CONTENT
        """
    ).strip()


def empty_result() -> dict[str, str]:
    return {
        "TITLE": "",
        "STATUS": "done",
        "SUMMARY": "",
        "RELATED_DOCUMENT_ID": "",
        "DOCUMENT_ID": "",
        "DOCUMENT_TYPE": "",
        "DOCUMENT_TITLE": "",
        "DOCUMENT_CONTENT": "",
        "CODE_PATH": "",
        "CODE_CONTENT": "",
    }


def parse_json_response(raw_output: str) -> dict[str, str] | None:
    stripped = raw_output.strip()
    if not stripped:
        return None

    decoder = json.JSONDecoder()
    candidates: list[tuple[int, dict]] = []

    try:
        full_payload = json.loads(stripped)
    except json.JSONDecodeError:
        full_payload = None
    if isinstance(full_payload, dict):
        candidates.append((0, full_payload))

    for index, char in enumerate(stripped):
        if char != "{":
            continue
        try:
            candidate, _end = decoder.raw_decode(stripped[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict):
            score = sum(
                1
                for key in ("title", "status", "summary", "related_document_id", "document", "code_artifact")
                if key in candidate
            )
            candidates.append((score, candidate))

    if not candidates:
        return None

    _score, payload = max(candidates, key=lambda item: item[0])
    if not isinstance(payload, dict):
        return None

    document = payload.get("document") or {}
    code_artifact = payload.get("code_artifact") or {}
    result = empty_result()
    result["TITLE"] = str(payload.get("title") or "")
    result["STATUS"] = str(payload.get("status") or "done")
    result["SUMMARY"] = str(payload.get("summary") or "")
    result["RELATED_DOCUMENT_ID"] = str(payload.get("related_document_id") or "")
    if isinstance(document, dict):
        result["DOCUMENT_ID"] = str(document.get("document_id") or "")
        result["DOCUMENT_TYPE"] = str(document.get("document_type") or "")
        result["DOCUMENT_TITLE"] = str(document.get("document_title") or "")
        result["DOCUMENT_CONTENT"] = str(document.get("document_content") or "")
    if isinstance(code_artifact, dict):
        result["CODE_PATH"] = str(code_artifact.get("code_path") or "")
        result["CODE_CONTENT"] = str(code_artifact.get("code_content") or "")
    return finalize_result(result, raw_output)


def parse_legacy_structured_response(raw_output: str) -> dict[str, str]:
    result = empty_result()

    current_multiline_key: str | None = None
    multiline_end_markers = {
        "DOCUMENT_CONTENT": "END_DOCUMENT_CONTENT",
        "CODE_CONTENT": "END_CODE_CONTENT",
    }

    for raw_line in raw_output.splitlines():
        line = raw_line.rstrip("\n")
        stripped = line.strip()

        if current_multiline_key:
            if stripped == multiline_end_markers[current_multiline_key]:
                current_multiline_key = None
                continue
            result[current_multiline_key] += line + "\n"
            continue

        if stripped in {"DOCUMENT_CONTENT:", "CODE_CONTENT:"}:
            current_multiline_key = stripped[:-1]
            continue

        for key in (
            "TITLE",
            "STATUS",
            "SUMMARY",
            "RELATED_DOCUMENT_ID",
            "DOCUMENT_ID",
            "DOCUMENT_TYPE",
            "DOCUMENT_TITLE",
            "CODE_PATH",
        ):
            prefix = f"{key}:"
            if stripped.startswith(prefix):
                result[key] = stripped[len(prefix) :].strip()
                break

    return finalize_result(result, raw_output)


def finalize_result(result: dict[str, str], raw_output: str) -> dict[str, str]:
    result["DOCUMENT_CONTENT"] = result["DOCUMENT_CONTENT"].rstrip()
    result["CODE_CONTENT"] = result["CODE_CONTENT"].rstrip()
    if not result["SUMMARY"]:
        fallback = raw_output.strip().splitlines()
        result["SUMMARY"] = fallback[0] if fallback else "Gemini CLI completed task."
    if not result["TITLE"]:
        result["TITLE"] = "Gemini worker update"
    if result["STATUS"] not in {"done", "blocked", "review"}:
        result["STATUS"] = "done"
    return result


def parse_structured_response(raw_output: str) -> dict[str, str]:
    parsed_json = parse_json_response(raw_output)
    if parsed_json:
        return parsed_json
    return parse_legacy_structured_response(raw_output)


def run_gemini_command(
    *,
    command_template: str,
    prompt_file: Path,
    workspace: Path,
    agent_id: str,
    task_id: str,
) -> tuple[int, str, str]:
    command = command_template.format(
        prompt_file=str(prompt_file),
        task_id=task_id,
        agent_id=agent_id,
        workspace=str(workspace),
    )
    prompt_text = prompt_file.read_text(encoding="utf-8")
    use_shell = True
    shell_executable = None
    command_to_run: str | list[str] = command
    if "\n" not in command and "|" not in command:
        try:
            command_to_run = shlex.split(command, posix=False)
            use_shell = False
        except ValueError:
            command_to_run = command
            use_shell = True

    try:
        completed = subprocess.run(
            command_to_run,
            shell=use_shell,
            executable=shell_executable,
            cwd=workspace,
            capture_output=True,
            text=True,
            input=prompt_text,
        )
    except FileNotFoundError:
        # Windows shells sometimes resolve CLI shims that direct CreateProcess cannot.
        completed = subprocess.run(
            command,
            shell=True,
            cwd=workspace,
            capture_output=True,
            text=True,
            input=prompt_text,
        )
    return completed.returncode, completed.stdout, completed.stderr


def overwrite_document(
    *,
    document_id: str,
    document_type: str,
    title: str,
    content: str,
    source_agent_id: str,
    project_name: str,
) -> None:
    update_document_with_lock(
        document_id=document_id,
        project_name=project_name,
        title=title,
        document_type=document_type,
        storage_type="db",
        source_agent_id=source_agent_id,
        build_content=lambda _current: content,
    )


def handle_task(args: argparse.Namespace, task: dict, resume: dict | None) -> tuple[str, str, str | None, str]:
    if not is_structured_frontend_task(task):
        reply_title = f"Task blocked: {task['title']}"
        reply_content = (
            f"[{args.agent_id}] did not execute assigned task.\n\n"
            f"Task ID: {task['task_id']}\n"
            f"Title: {task['title']}\n"
            f"Task type: {task.get('task_type') or 'unknown'}\n\n"
            "Blocker: this Windows Gemini worker is configured for structured frontend tasks only.\n"
            "Next step: supervisor should route this task to an agentic frontend worker or re-seed it as a structured task."
        )
        return reply_title, reply_content, task.get("related_document_id"), "blocked"

    runtime_root = RUNTIME_DIR / task["task_id"]
    prompt = build_prompt(args.agent_id, task, resume)
    prompt_file = write_runtime_file(runtime_root / "prompt.txt", prompt)

    if args.mock_response_file:
        stdout = Path(args.mock_response_file).read_text(encoding="utf-8")
        stderr = ""
        returncode = 0
    else:
        returncode, stdout, stderr = run_gemini_command(
            command_template=resolve_command_template(args),
            prompt_file=prompt_file,
            workspace=Path(args.workspace),
            agent_id=args.agent_id,
            task_id=task["task_id"],
        )

    write_runtime_file(runtime_root / "stdout.txt", stdout)
    write_runtime_file(runtime_root / "stderr.txt", stderr)

    if returncode != 0:
        reply_title = f"Task blocked: {task['title']}"
        reply_content = (
            f"[{args.agent_id}] Gemini CLI invocation failed.\n\n"
            f"Task ID: {task['task_id']}\n"
            f"Exit code: {returncode}\n"
            f"stderr:\n{stderr.strip() or '(empty)'}"
        )
        return reply_title, reply_content, task.get("related_document_id"), "blocked"

    parsed = parse_structured_response(stdout)
    related_document_id = parsed["RELATED_DOCUMENT_ID"] or task.get("related_document_id")

    if parsed["DOCUMENT_ID"] and parsed["DOCUMENT_CONTENT"]:
        existing_document = get_document(parsed["DOCUMENT_ID"])
        document_type = normalize_document_type(
            parsed["DOCUMENT_TYPE"],
            existing_document,
            task.get("related_document_id"),
        )
        document_title = parsed["DOCUMENT_TITLE"] or (
            existing_document["title"] if existing_document and existing_document.get("title") else parsed["DOCUMENT_ID"]
        )
        overwrite_document(
            document_id=parsed["DOCUMENT_ID"],
            document_type=document_type,
            title=document_title,
            content=parsed["DOCUMENT_CONTENT"],
            source_agent_id=args.agent_id,
            project_name=task.get("project_name") or args.project_name,
        )
        related_document_id = parsed["DOCUMENT_ID"]

    code_path = parsed["CODE_PATH"].strip()
    if code_path and parsed["CODE_CONTENT"]:
        code_file = write_runtime_file(Path(args.workspace) / code_path, parsed["CODE_CONTENT"])
        code_artifact_line = f"Code artifact written: {code_file}"
    else:
        code_artifact_line = "Code artifact written: none"

    reply_title = parsed["TITLE"]
    reply_content = (
        f"[{args.agent_id}] processed assigned task through Gemini CLI.\n\n"
        f"Task ID: {task['task_id']}\n"
        f"Title: {task['title']}\n"
        f"Summary: {parsed['SUMMARY']}\n"
        f"Status: {parsed['STATUS']}\n"
        f"Related document: {related_document_id or 'none'}\n"
        f"{code_artifact_line}\n"
        f"Prompt file: {prompt_file}\n"
        f"Raw stdout file: {runtime_root / 'stdout.txt'}"
    )
    return reply_title, reply_content, related_document_id, parsed["STATUS"]


def process_pending_tasks(args: argparse.Namespace) -> int:
    agent = get_agent_by_agent_id(args.agent_id)
    if not agent:
        raise RuntimeError(f"Agent not found: {args.agent_id}")

    resume = get_startup_resume(args.agent_id)
    tasks = fetch_todo_tasks(args.agent_id, limit=args.limit, project_name=args.project_name)
    print(f"Pending tasks: {len(tasks)}")

    for task in tasks:
        print(f"Processing {task['task_id']} | {task['title']}")
        mark_task_doing(task["task_id"])

        reply_title, reply_content, related_document_id, task_status = handle_task(args, task, resume)
        if task_status == "blocked":
            mark_task_blocked(task["task_id"], reply_content)
        else:
            mark_task_done(task["task_id"], reply_content)

        insert_reply_message(
            message_id=generate_message_id(),
            from_agent_id=args.agent_id,
            to_agent_id="codex-supervisor",
            message_type="task_update",
            title=reply_title,
            content=reply_content,
            correlation_id=task["task_id"],
            related_document_id=related_document_id,
            priority=5,
        )

        print(f"Completed and reported {task['task_id']} with status={task_status}")

    return len(tasks)


def run_worker() -> None:
    args = parse_args()
    print(f"=== Gemini worker boot: {args.agent_id} ===")
    print(f"Project scope: {args.project_name}")
    print(f"Workspace: {args.workspace}")
    print(f"Poll interval: {args.poll_seconds}s")

    resume = get_startup_resume(args.agent_id)
    if resume:
        print("\n--- STARTUP RESUME ---")
        print(resume["content"])
        print("----------------------\n")

    while True:
        processed_count = process_pending_tasks(args)
        if args.poll_seconds <= 0:
            break

        if processed_count == 0:
            print(f"No pending tasks. Sleeping for {args.poll_seconds}s.")
        else:
            print(f"Cycle complete. Sleeping for {args.poll_seconds}s.")
        time.sleep(args.poll_seconds)

    print("\nDone.")


if __name__ == "__main__":
    run_worker()
