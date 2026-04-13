from __future__ import annotations

import argparse
import base64
from pathlib import Path
import time

from coordination_core.gemini_adapter import (
    generate_message_id,
    normalize_document_type,
    parse_structured_response,
    run_gemini_command,
    write_runtime_file,
)
from coordination_core.constants import FRONTEND_IMPLEMENTATION_DOCUMENT_ID, PRIMARY_PROJECT_NAME
from coordination_core.gemini_structured import (
    build_frontend_implementation_fallback_document,
    build_structured_prompt,
    is_frontend_implementation_task,
)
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
from task_routing import is_structured_frontend_task


DEFAULT_AGENT_ID = "gemini-frontend"
DEFAULT_PROJECT_NAME = PRIMARY_PROJECT_NAME
RUNTIME_DIR = Path(__file__).resolve().parent / "runtime" / "gemini_worker"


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


def resolve_command_template(args: argparse.Namespace) -> str:
    if args.command_template_b64:
        return base64.b64decode(args.command_template_b64.encode("ascii")).decode("utf-8")
    return args.command_template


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
    prompt = build_structured_prompt(args.agent_id, task, resume)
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
    elif is_frontend_implementation_task(task):
        # Gemini sometimes returns only code for this task. Persisting a fallback
        # implementation plan keeps supervisor from reseeding the same frontend
        # implementation work forever.
        overwrite_document(
            document_id=FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
            document_type="design",
            title="Frontend Implementation Plan",
            content=build_frontend_implementation_fallback_document(task),
            source_agent_id=args.agent_id,
            project_name=task.get("project_name") or args.project_name,
        )
        related_document_id = FRONTEND_IMPLEMENTATION_DOCUMENT_ID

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
    # Structured worker reads only its own project-scoped todo queue. Supervisor
    # remains responsible for re-routing anything that does not fit this lane.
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
