from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
import shlex
import subprocess
import uuid

# Gemini structured and agentic workers share the same runtime-file, JSON
# parsing, and CLI execution behavior. Keeping it here prevents format drift
# between the two adapters.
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


def write_runtime_file(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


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
        completed = subprocess.run(
            command,
            shell=True,
            cwd=workspace,
            capture_output=True,
            text=True,
            input=prompt_text,
        )
    return completed.returncode, completed.stdout, completed.stderr
