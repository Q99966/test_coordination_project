from __future__ import annotations

import argparse
import base64
from pathlib import Path, PurePosixPath
import textwrap
import time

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
from gemini_worker import (
    generate_message_id,
    normalize_document_type,
    parse_structured_response,
    run_gemini_command,
    write_runtime_file,
)
from task_routing import FRONTEND_AGENTIC_ROUTE, detect_route, should_agentic_worker_process


DEFAULT_AGENT_ID = "gemini-frontend"
DEFAULT_PROJECT_NAME = "voice-assistant"
RUNTIME_DIR = Path(__file__).resolve().parent / "runtime" / "gemini_agentic_worker"
DEFAULT_AGENTIC_HANDOFF_DOCUMENT_ID = "frontend-agentic-handoff"
DEFAULT_AGENTIC_ARTIFACT_DIR = PurePosixPath("generated/agentic")
DEFAULT_AGENTIC_PROPOSAL_DIR = DEFAULT_AGENTIC_ARTIFACT_DIR / "proposals"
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
PROTECTED_SHARED_DOCUMENT_IDS = {
    "api-contract",
    "backend-implementation-plan",
    "frontend-implementation-plan",
    "integration-review-package",
    "project-sync-summary",
}
APPROVED_NEW_FILE_TOP_LEVELS = {"generated", "frontend", "backend"}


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


def build_prompt(agent_id: str, task: dict, resume: dict | None) -> str:
    resume_content = resume["content"] if resume else "No startup resume found."
    direct_edit_rule = (
        "You may inspect and directly edit workspace files via tools if the task requires it."
        if task.get("_allow_direct_tool_edits")
        else (
            "You may inspect files and reason across multiple files, but do not directly modify workspace files via tools. "
            "Return final file content through code_artifact so the adapter can write proposal artifacts safely. "
            "In this mode, code artifacts will be stored under generated/agentic rather than overwriting application files."
        )
    )
    return textwrap.dedent(
        f"""
        You are the Windows-side Gemini CLI agentic frontend worker for the shared AI coordination system.

        Agent id: {agent_id}
        Project: {task.get("project_name")}
        Task id: {task["task_id"]}
        Title: {task["title"]}
        Description: {task.get("description") or ""}
        Priority: {task.get("priority")}
        Task type: {task.get("task_type")}
        Execution route: {detect_route(task) or "unknown"}

        Startup resume:
        {resume_content}

        You may explore the workspace and use Gemini CLI's normal coding workflow.
        {direct_edit_rule}
        Return JSON only after you finish the task. Do not add prose before or after the JSON object.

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
        - Use tools if they help you complete the task safely.
        - Prefer editing existing repo files when doing a real refactor.
        - If you update a shared document, fill document.*.
        - If you want the adapter to write or overwrite a repo file, fill code_artifact.* with the final content.
        - If direct tool edits are disabled, treat code_artifact as a proposal channel. The adapter will redirect file output into generated/agentic proposals instead of overwriting repo files in place.
        - New files should normally live under generated/agentic, frontend, or backend. Do not invent new root-level files unless you are intentionally editing an existing file at that path.
        - Keep STATUS truthful. Use blocked if the task cannot be completed safely.
        - SUMMARY should mention important files or artifacts when relevant.
        - If you cannot follow the JSON schema exactly, return a blocked result in the legacy fallback format.

        Legacy fallback format:
        TITLE: <short title>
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


def normalize_relative_artifact_path(relative_path: str) -> PurePosixPath:
    candidate = (relative_path or "").strip().replace("\\", "/")
    while candidate.startswith("./"):
        candidate = candidate[2:]

    if not candidate:
        raise ValueError("Empty code artifact path.")

    normalized = PurePosixPath(candidate)
    if normalized.is_absolute() or ".." in normalized.parts:
        raise ValueError(f"Unsafe code artifact path: {relative_path}")
    return normalized


def resolve_code_artifact_target(
    workspace: Path,
    relative_path: str,
    *,
    allow_existing_file_write: bool,
) -> tuple[Path, str, str | None]:
    normalized = normalize_relative_artifact_path(relative_path)
    output_path = workspace.joinpath(*normalized.parts)

    if not allow_existing_file_write:
        if normalized.parts[: len(DEFAULT_AGENTIC_ARTIFACT_DIR.parts)] == DEFAULT_AGENTIC_ARTIFACT_DIR.parts:
            return output_path, normalized.as_posix(), None

        redirected = DEFAULT_AGENTIC_PROPOSAL_DIR / normalized
        return workspace.joinpath(*redirected.parts), redirected.as_posix(), normalized.as_posix()

    if output_path.exists():
        return output_path, normalized.as_posix(), None

    top_level = normalized.parts[0] if normalized.parts else ""
    if top_level in APPROVED_NEW_FILE_TOP_LEVELS:
        return output_path, normalized.as_posix(), None

    redirected = DEFAULT_AGENTIC_ARTIFACT_DIR / normalized
    return workspace.joinpath(*redirected.parts), redirected.as_posix(), normalized.as_posix()


def write_code_artifact(
    workspace: Path,
    relative_path: str,
    content: str,
    *,
    allow_existing_file_write: bool,
) -> tuple[str, str | None]:
    output_path, _output_relative_path, redirected_from = resolve_code_artifact_target(
        workspace,
        relative_path,
        allow_existing_file_write=allow_existing_file_write,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return str(output_path), redirected_from


def resolve_agentic_document_target(
    task: dict,
    parsed: dict[str, str],
) -> tuple[str, str, str]:
    requested_document_id = (parsed["DOCUMENT_ID"] or "").strip()
    requested_document_title = (parsed["DOCUMENT_TITLE"] or "").strip()
    requested_document_type = (parsed["DOCUMENT_TYPE"] or "").strip()

    if not requested_document_id:
        return requested_document_id, requested_document_title, requested_document_type

    if requested_document_id not in PROTECTED_SHARED_DOCUMENT_IDS:
        return requested_document_id, requested_document_title, requested_document_type

    fallback_title = "Frontend Agentic Handoff"
    fallback_type = requested_document_type or "design"
    return DEFAULT_AGENTIC_HANDOFF_DOCUMENT_ID, fallback_title, fallback_type


def handle_task(args: argparse.Namespace, task: dict, resume: dict | None) -> tuple[str, str, str | None, str]:
    runtime_root = RUNTIME_DIR / task["task_id"]
    prompt_task = dict(task)
    prompt_task["_allow_direct_tool_edits"] = args.allow_direct_tool_edits
    prompt = build_prompt(args.agent_id, prompt_task, resume)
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
        document_id, document_title, document_type_hint = resolve_agentic_document_target(task, parsed)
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
