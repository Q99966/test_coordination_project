from __future__ import annotations

from typing import Any, Optional

from .connection import get_conn


def get_agent_by_agent_id(agent_id: str) -> Optional[dict[str, Any]]:
    sql = """
    SELECT id, agent_id, name, platform, role, model, status
    FROM agents
    WHERE agent_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (agent_id,))
            return cur.fetchone()


def get_startup_resume(agent_id: str) -> Optional[dict[str, Any]]:
    document_id_map = {
        "codex-supervisor": "codex-supervisor-startup-resume",
        "codex-backend": "codex-backend-startup-resume",
        "gemini-frontend": "gemini-frontend-startup-resume",
    }
    document_id = document_id_map.get(agent_id)
    if not document_id:
        return None

    sql = """
    SELECT id, document_id, title, content, version, updated_at
    FROM documents
    WHERE document_id = %s
      AND is_active = TRUE
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (document_id,))
            return cur.fetchone()

