from __future__ import annotations

import textwrap

from db import get_document

from coordination_core.constants import (
    API_CONTRACT_DOCUMENT_ID,
    FRONTEND_IMPLEMENTATION_DOCUMENT_ID,
    FRONTEND_IMPLEMENTATION_TASK_TITLE,
)
from coordination_core.project_blueprints import structured_frontend_output_hint


# Keep structured-worker prompt and fallback helpers separate from the CLI
# adapter so the worker entrypoint stays focused on task state transitions.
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


def extract_contract_block(content: str, section: str) -> str:
    start_marker = f"<!-- BEGIN:{section} -->"
    end_marker = f"<!-- END:{section} -->"
    if start_marker not in content or end_marker not in content:
        return content.strip()
    _, remainder = content.split(start_marker, 1)
    block, _ = remainder.split(end_marker, 1)
    return block.strip()


def is_frontend_implementation_task(task: dict) -> bool:
    return (task.get("title") or "").strip() == FRONTEND_IMPLEMENTATION_TASK_TITLE


def build_frontend_implementation_fallback_document(task: dict) -> str:
    api_contract = get_document(API_CONTRACT_DOCUMENT_ID)
    api_contract_version = api_contract.get("version") if api_contract else "unknown"
    frontend_block = ""
    if api_contract:
        frontend_block = extract_contract_block(api_contract.get("content") or "", "frontend")
    target_code_path, _hint = structured_frontend_output_hint(task)
    artifact_line = target_code_path or "generated/frontend_client.ts"

    lines = [
        "# Frontend Implementation Plan",
        "",
        f"Source task: {task['task_id']} | {task['title']}",
        f"Based on api-contract version: {api_contract_version}",
        "",
        "## Implementation Scope",
        "",
        "- Build the client-side polling/update behavior against the shared API contract.",
        "- Keep the worker or UI shell tolerant to forward-compatible fields.",
    ]
    if frontend_block:
        lines.extend(
            [
                "",
                "## Contract Snapshot",
                "",
                frontend_block,
            ]
        )
    lines.extend(
        [
            "",
            "## Generated Artifact",
            "",
            f"- `{artifact_line}`",
            "",
            "## Frontend Delivery Checklist",
            "",
            "- Poll task list using stable ordering and preserve `task_id` as the primary client key.",
            f"- Update `{FRONTEND_IMPLEMENTATION_DOCUMENT_ID}` so supervisor can stop reseeding the same task.",
            "- Surface `related_document_id` so operators can jump to shared docs such as `api-contract`.",
            "- Persist or display `message_id` after task update submission as an acknowledgement handle.",
            "- Ignore unknown response fields without breaking rendering.",
        ]
    )
    return "\n".join(lines)


def build_structured_prompt(agent_id: str, task: dict, resume: dict | None) -> str:
    resume_content = resume["content"] if resume else "No startup resume found."
    related_document_content = format_related_document(task)
    execution_mode = "structured"
    target_code_path, blueprint_hint = structured_frontend_output_hint(task)
    blueprint_instruction = ""
    if target_code_path:
        blueprint_instruction += f"\nTarget code artifact path: {target_code_path}"
    if blueprint_hint:
        blueprint_instruction += f"\nBlueprint-specific instruction: {blueprint_hint}"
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
        {blueprint_instruction}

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
        - If a target code artifact path is provided above, use that path exactly.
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
