from __future__ import annotations

from typing import Optional

from .connection import get_conn


def fetch_pending_messages(agent_id: str, limit: int = 10) -> list[dict]:
    sql = """
    SELECT
        m.id,
        m.message_id,
        m.message_type,
        m.priority,
        m.title,
        m.content,
        m.related_document_id,
        m.parent_message_id,
        m.correlation_id,
        m.status,
        m.created_at,
        af.agent_id AS from_agent,
        at.agent_id AS to_agent
    FROM agent_messages m
    JOIN agents at ON m.to_agent_id = at.id
    LEFT JOIN agents af ON m.from_agent_id = af.id
    WHERE at.agent_id = %s
      AND m.status = 'pending'
    ORDER BY m.priority ASC, m.created_at ASC
    LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (agent_id, limit))
            return cur.fetchall()


def fetch_supervisor_updates(limit: int = 20) -> list[dict]:
    sql = """
    SELECT
        m.id,
        m.message_id,
        m.message_type,
        m.priority,
        m.title,
        m.content,
        m.related_document_id,
        m.parent_message_id,
        m.correlation_id,
        m.status,
        m.created_at,
        af.agent_id AS from_agent,
        at.agent_id AS to_agent
    FROM agent_messages m
    JOIN agents at ON m.to_agent_id = at.id
    LEFT JOIN agents af ON m.from_agent_id = af.id
    WHERE at.agent_id = 'codex-supervisor'
      AND m.status = 'pending'
    ORDER BY m.priority ASC, m.created_at ASC
    LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (limit,))
            return cur.fetchall()


def fetch_supervisor_updates_for_project(
    project_name: str,
    limit: int = 20,
) -> list[dict]:
    sql = """
    SELECT
        m.id,
        m.message_id,
        m.message_type,
        m.priority,
        m.title,
        m.content,
        m.related_document_id,
        m.parent_message_id,
        m.correlation_id,
        m.status,
        m.created_at,
        af.agent_id AS from_agent,
        at.agent_id AS to_agent
    FROM agent_messages m
    JOIN agents at ON m.to_agent_id = at.id
    LEFT JOIN agents af ON m.from_agent_id = af.id
    LEFT JOIN tasks t ON m.correlation_id = t.task_id
    WHERE at.agent_id = 'codex-supervisor'
      AND m.status = 'pending'
      AND t.project_name = %s
    ORDER BY m.priority ASC, m.created_at ASC
    LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (project_name, limit))
            return cur.fetchall()


def mark_message_processed(message_id: str) -> None:
    sql = """
    UPDATE agent_messages
    SET status = 'processed',
        acked_at = NOW(),
        processed_at = NOW()
    WHERE message_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (message_id,))
        conn.commit()


def insert_reply_message(
    *,
    message_id: str,
    from_agent_id: str,
    to_agent_id: str,
    message_type: str,
    title: str,
    content: str,
    parent_message_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    related_document_id: Optional[str] = None,
    priority: int = 5,
) -> None:
    sql = """
    INSERT INTO agent_messages (
        message_id,
        from_agent_id,
        to_agent_id,
        message_type,
        priority,
        title,
        content,
        related_document_id,
        parent_message_id,
        correlation_id,
        status
    )
    VALUES (
        %s,
        (SELECT id FROM agents WHERE agent_id = %s),
        (SELECT id FROM agents WHERE agent_id = %s),
        %s,
        %s,
        %s,
        %s,
        %s,
        %s,
        %s,
        'pending'
    )
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    message_id,
                    from_agent_id,
                    to_agent_id,
                    message_type,
                    priority,
                    title,
                    content,
                    related_document_id,
                    parent_message_id,
                    correlation_id,
                ),
            )
        conn.commit()


def fetch_recent_task_updates(
    project_name: str,
    limit: int = 20,
) -> list[dict]:
    sql = """
    SELECT
        m.message_id,
        m.message_type,
        m.title,
        m.content,
        m.related_document_id,
        m.correlation_id,
        m.status,
        m.created_at,
        af.agent_id AS from_agent,
        at.agent_id AS to_agent,
        t.project_name
    FROM agent_messages m
    JOIN agents at ON m.to_agent_id = at.id
    LEFT JOIN agents af ON m.from_agent_id = af.id
    JOIN tasks t ON m.correlation_id = t.task_id
    WHERE t.project_name = %s
      AND m.message_type = 'task_update'
    ORDER BY m.created_at DESC
    LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (project_name, limit))
            return cur.fetchall()

