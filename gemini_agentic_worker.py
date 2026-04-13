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
from coordination_core.constants import PRIMARY_PROJECT_NAME
from coordination_core.gemini_agentic_support import (
    build_agentic_prompt,
    resolve_agentic_document_target,
    write_code_artifact,
)
from db import (
    fetch_all_tasks,
    get_agent_by_agent_id,
    get_document,
    get_startup_resume,
    insert_reply_message,
    mark_task_blocked,
    mark_task_doing,
    mark_task_done,
    update_document_with_lock,
)
from task_routing import FRONTEND_AGENTIC_ROUTE, detect_route, should_agentic_worker_process


DEFAULT_AGENT_ID = "gemini-frontend"
DEFAULT_PROJECT_NAME = PRIMARY_PROJECT_NAME
RUNTIME_DIR = Path(__file__).resolve().parent / "runtime" / "gemini_agentic_worker"
SAFE_AGENTIC_COMMAND_TEMPLATE = (
    'gemini -p "Use the stdin content as the full agentic task context. '
    'You may inspect files when needed, but do not modify workspace files directly. '
    'Return JSON only at the end." --output-format text --approval-mode plan'
)
DIRECT_EDIT_AGENTIC_COMMAND_TEMPLATE = (
    'gemini -p "Use the stdin content as the full agentic task context. '
    'You may use tools when needed. Return JSON only at the end." '
    '--output-format text --approval-mode auto_edit'
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Windows-side Gemini CLI agentic frontend worker for open-ended repo exploration tasks."
    )
    parser.add_argument("--agent-id", default=DEFAULT_AGENT_ID)
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument(
        "--command-template",
        default="",
        help="Shell command template used to invoke Gemini CLI. The full prompt content is always sent on stdin.",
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
        help="Optional local file used instead of invoking Gemini CLI. Useful for testing the agentic adapter.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=int,
        default=0,
        help="If greater than zero, keep polling for new tasks every N seconds.",
    )
    parser.add_argument(
        "--allow-direct-tool-edits",
        action="store_true",
        help="Allow Gemini CLI to directly edit workspace files via tools. Disabled by default.",
    )
    return parser.parse_args()


def resolve_command_template(args: argparse.Namespace) -> str:
    if args.command_template_b64:
        return base64.b64decode(args.command_template_b64.encode("ascii")).decode("utf-8")
    if args.command_template:
        return args.command_template
    if args.allow_direct_tool_edits:
        return DIRECT_EDIT_AGENTIC_COMMAND_TEMPLATE
    return SAFE_AGENTIC_COMMAND_TEMPLATE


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
    runtime_root = RUNTIME_DIR / task["task_id"]
    prompt_task = dict(task)
    prompt_task["_allow_direct_tool_edits"] = args.allow_direct_tool_edits
    prompt = build_agentic_prompt(args.agent_id, prompt_task, resume)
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
            f"[{args.agent_id}] Gemini CLI invocation failed in agentic mode.\n\n"
            f"Task ID: {task['task_id']}\n"
            f"Exit code: {returncode}\n"
            f"stderr:\n{stderr.strip() or '(empty)'}"
        )
        return reply_title, reply_content, task.get("related_document_id"), "blocked"

    parsed = parse_structured_response(stdout)
    related_document_id = parsed["RELATED_DOCUMENT_ID"] or task.get("related_document_id")

    if parsed["DOCUMENT_ID"] and parsed["DOCUMENT_CONTENT"]:
        document_id, document_title, document_type_hint = resolve_agentic_document_target(parsed)
        existing_document = get_document(document_id)
        document_type = normalize_document_type(
            document_type_hint,
            existing_document,
            task.get("related_document_id"),
        )
        document_title = document_title or (
            existing_document["title"] if existing_document and existing_document.get("title") else document_id
        )
        overwrite_document(
            document_id=document_id,
            document_type=document_type,
            title=document_title,
            content=parsed["DOCUMENT_CONTENT"],
            source_agent_id=args.agent_id,
            project_name=task.get("project_name") or args.project_name,
        )
        related_document_id = document_id

    code_path = parsed["CODE_PATH"].strip()
    if code_path and parsed["CODE_CONTENT"]:
        try:
            # Proposal-only mode routes edits into generated/agentic/proposals so
            # reviewers can inspect them before applying to real app files.
            written_path, redirected_from = write_code_artifact(
                Path(args.workspace),
                code_path,
                parsed["CODE_CONTENT"],
                allow_existing_file_write=args.allow_direct_tool_edits,
            )
            if redirected_from:
                code_artifact_line = (
                    f"Code artifact written: {written_path}\n"
                    f"Code artifact path redirected from: {redirected_from}"
                )
            else:
                code_artifact_line = f"Code artifact written: {written_path}"
        except ValueError as exc:
            parsed["STATUS"] = "blocked"
            summary = f"Unsafe code artifact path rejected: {exc}"
            code_artifact_line = "Code artifact written: none"
    else:
        code_artifact_line = "Code artifact written: none"

    summary = locals().get("summary", parsed["SUMMARY"])
    if not stdout.strip():
        summary = f"Gemini agentic worker returned no stdout. stderr={stderr.strip() or '(empty)'}"

    reply_content = (
        f"[{args.agent_id}] processed assigned task through Gemini agentic worker.\n\n"
        f"Task ID: {task['task_id']}\n"
        f"Title: {task['title']}\n"
        f"Summary: {summary}\n"
        f"Status: {parsed['STATUS']}\n"
        f"Related document: {related_document_id or 'none'}\n"
        f"{code_artifact_line}\n"
        f"Prompt file: {prompt_file}\n"
        f"Raw stdout file: {runtime_root / 'stdout.txt'}"
    )
    return parsed["TITLE"], reply_content, related_document_id, parsed["STATUS"]


def run_worker() -> None:
    args = parse_args()
    agent = get_agent_by_agent_id(args.agent_id)
    if not agent:
        raise RuntimeError(f"Agent not found: {args.agent_id}")

    print(f"=== Gemini agentic worker boot: {args.agent_id} ===")
    print(f"Project scope: {args.project_name}")
    print(f"Workspace: {args.workspace}")
    print(f"Direct tool edits enabled: {args.allow_direct_tool_edits}")

    resume = get_startup_resume(args.agent_id)
    if resume:
        print("\n--- STARTUP RESUME ---")
        print(resume["content"])
        print("----------------------\n")

    while True:
        all_tasks = fetch_all_tasks(limit=200, project_name=args.project_name)
        # Agentic execution depends on whole-project context so the worker can
        # ignore blocked source tasks and only consume the follow-up tasks that
        # supervisor explicitly routed into the open-ended lane.
        tasks = [
            task
            for task in all_tasks
            if task.get("assignee_agent") == args.agent_id
            and task.get("status") in {"todo", "review"}
            and detect_route(task) == FRONTEND_AGENTIC_ROUTE
            and should_agentic_worker_process(task, all_tasks)
        ]
        tasks.sort(key=lambda task: (task.get("priority") or 999, task.get("created_at")))
        tasks = tasks[: args.limit]
        print(f"Pending agentic tasks: {len(tasks)}")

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

        if args.poll_seconds <= 0:
            break
        if tasks:
            print(f"Cycle complete. Sleeping for {args.poll_seconds}s.")
        else:
            print(f"No pending agentic tasks. Sleeping for {args.poll_seconds}s.")
        time.sleep(args.poll_seconds)

    print("\nDone.")


if __name__ == "__main__":
    run_worker()
