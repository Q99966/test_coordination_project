from __future__ import annotations

from pathlib import Path, PurePosixPath
import textwrap

from task_routing import detect_route


DEFAULT_AGENTIC_HANDOFF_DOCUMENT_ID = "frontend-agentic-handoff"
DEFAULT_AGENTIC_ARTIFACT_DIR = PurePosixPath("generated/agentic")
DEFAULT_AGENTIC_PROPOSAL_DIR = DEFAULT_AGENTIC_ARTIFACT_DIR / "proposals"
PROTECTED_SHARED_DOCUMENT_IDS = {
    "api-contract",
    "backend-implementation-plan",
    "frontend-implementation-plan",
    "integration-review-package",
    "project-sync-summary",
}
APPROVED_NEW_FILE_TOP_LEVELS = {"generated", "frontend", "backend"}


# Agentic tasks can touch many files and documents. These helpers centralize
# the safety rails so the worker body stays short and the redirect rules are
# applied consistently.
def build_agentic_prompt(agent_id: str, task: dict, resume: dict | None) -> str:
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

    # Proposal-only mode must never overwrite arbitrary app files. Existing
    # generated/agentic paths are preserved, while everything else is redirected
    # into the proposal area for human review.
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


def resolve_agentic_document_target(parsed: dict[str, str]) -> tuple[str, str, str]:
    requested_document_id = (parsed["DOCUMENT_ID"] or "").strip()
    requested_document_title = (parsed["DOCUMENT_TITLE"] or "").strip()
    requested_document_type = (parsed["DOCUMENT_TYPE"] or "").strip()

    if not requested_document_id:
        return requested_document_id, requested_document_title, requested_document_type

    # Shared coordination documents stay protected from free-form agentic edits.
    # When Gemini tries to write one directly, redirect the content into a
    # dedicated handoff document for human or supervisor review.
    if requested_document_id not in PROTECTED_SHARED_DOCUMENT_IDS:
        return requested_document_id, requested_document_title, requested_document_type

    fallback_title = "Frontend Agentic Handoff"
    fallback_type = requested_document_type or "design"
    return DEFAULT_AGENTIC_HANDOFF_DOCUMENT_ID, fallback_title, fallback_type
