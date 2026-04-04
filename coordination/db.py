from __future__ import annotations

from typing import Any, Callable, Optional
import psycopg
from psycopg.rows import dict_row

from config import settings


def get_conn():
    return psycopg.connect(settings.dsn, row_factory=dict_row)


# =========================
# Agents / Resume
# =========================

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


def get_document(document_id: str) -> Optional[dict[str, Any]]:
    sql = """
    SELECT
        d.id,
        d.document_id,
        d.project_name,
        d.title,
        d.document_type,
        d.storage_type,
        d.content,
        d.version,
        d.updated_at,
        a.agent_id AS source_agent
    FROM documents d
    LEFT JOIN agents a ON d.source_agent_id = a.id
    WHERE d.document_id = %s
      AND d.is_active = TRUE
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (document_id,))
            return cur.fetchone()


# =========================
# Messages
# =========================

def fetch_pending_messages(agent_id: str, limit: int = 10) -> list[dict[str, Any]]:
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


def fetch_supervisor_updates(limit: int = 20) -> list[dict[str, Any]]:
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
) -> list[dict[str, Any]]:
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


# =========================
# Documents
# =========================

def upsert_document(
    *,
    document_id: str,
    project_name: str,
    title: str,
    document_type: str,
    storage_type: str,
    content: str,
    source_agent_id: str | None = None,
) -> None:
    sql = """
    INSERT INTO documents (
        document_id,
        project_name,
        title,
        document_type,
        storage_type,
        content,
        version,
        source_agent_id,
        updated_at
    )
    VALUES (
        %s,
        %s,
        %s,
        %s,
        %s,
        %s,
        1,
        (SELECT id FROM agents WHERE agent_id = %s),
        NOW()
    )
    ON CONFLICT (document_id)
    DO UPDATE SET
        content = EXCLUDED.content,
        version = documents.version + 1,
        source_agent_id = (SELECT id FROM agents WHERE agent_id = %s),
        updated_at = NOW()
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    document_id,
                    project_name,
                    title,
                    document_type,
                    storage_type,
                    content,
                    source_agent_id,
                    source_agent_id,
                ),
            )
        conn.commit()


def update_document_with_lock(
    *,
    document_id: str,
    project_name: str,
    title: str,
    document_type: str,
    storage_type: str,
    source_agent_id: str,
    build_content: Callable[[Optional[dict[str, Any]]], str],
) -> dict[str, Any]:
    select_sql = """
    SELECT
        d.id,
        d.document_id,
        d.project_name,
        d.title,
        d.document_type,
        d.storage_type,
        d.content,
        d.version,
        d.updated_at,
        a.agent_id AS source_agent
    FROM documents d
    LEFT JOIN agents a ON d.source_agent_id = a.id
    WHERE d.document_id = %s
      AND d.is_active = TRUE
    """
    insert_sql = """
    INSERT INTO documents (
        document_id,
        project_name,
        title,
        document_type,
        storage_type,
        content,
        version,
        source_agent_id,
        updated_at
    )
    VALUES (
        %s,
        %s,
        %s,
        %s,
        %s,
        %s,
        1,
        (SELECT id FROM agents WHERE agent_id = %s),
        NOW()
    )
    """
    update_sql = """
    UPDATE documents
    SET project_name = %s,
        title = %s,
        document_type = %s,
        storage_type = %s,
        content = %s,
        version = documents.version + 1,
        source_agent_id = (SELECT id FROM agents WHERE agent_id = %s),
        updated_at = NOW()
    WHERE document_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (document_id,))
            cur.execute(select_sql, (document_id,))
            current = cur.fetchone()
            content = build_content(current)

            if current:
                cur.execute(
                    update_sql,
                    (
                        project_name,
                        title,
                        document_type,
                        storage_type,
                        content,
                        source_agent_id,
                        document_id,
                    ),
                )
            else:
                cur.execute(
                    insert_sql,
                    (
                        document_id,
                        project_name,
                        title,
                        document_type,
                        storage_type,
                        content,
                        source_agent_id,
                    ),
                )

            cur.execute(select_sql, (document_id,))
            updated = cur.fetchone()
        conn.commit()

    if not updated:
        raise RuntimeError(f"Failed to update document: {document_id}")
    return updated


# =========================
# Tasks
# =========================

def fetch_todo_tasks(
    agent_id: str,
    limit: int = 10,
    project_name: str | None = None,
) -> list[dict[str, Any]]:
    sql = """
    SELECT
        t.id,
        t.task_id,
        t.project_name,
        t.title,
        t.description,
        t.task_type,
        t.priority,
        t.status,
        t.related_document_id,
        t.metadata,
        t.created_at,
        a.agent_id AS assignee_agent
    FROM tasks t
    JOIN agents a ON t.assignee_agent_id = a.id
    WHERE a.agent_id = %s
      AND t.status IN ('todo', 'blocked', 'review')
    ORDER BY t.priority ASC, t.created_at ASC
    LIMIT %s
    """
    params: list[Any] = [agent_id]
    if project_name is not None:
        sql = sql.replace(
            "ORDER BY t.priority ASC, t.created_at ASC",
            "  AND t.project_name = %s\n    ORDER BY t.priority ASC, t.created_at ASC",
        )
        params.append(project_name)
    params.append(limit)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def fetch_all_tasks(
    limit: int = 50,
    project_name: str | None = None,
) -> list[dict[str, Any]]:
    sql = """
    SELECT
        t.task_id,
        t.project_name,
        t.title,
        t.description,
        t.task_type,
        t.status,
        t.priority,
        t.related_document_id,
        t.result_summary,
        t.created_at,
        t.updated_at,
        a.agent_id AS assignee_agent
    FROM tasks t
    LEFT JOIN agents a ON t.assignee_agent_id = a.id
    ORDER BY t.created_at ASC
    LIMIT %s
    """
    params: list[Any] = []
    if project_name is not None:
        sql = sql.replace(
            "ORDER BY t.created_at ASC",
            "WHERE t.project_name = %s\n    ORDER BY t.created_at ASC",
        )
        params.append(project_name)
    params.append(limit)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def fetch_project_tasks(project_name: str, limit: int = 50) -> list[dict[str, Any]]:
    return fetch_all_tasks(limit=limit, project_name=project_name)


def get_task(task_id: str) -> Optional[dict[str, Any]]:
    sql = """
    SELECT
        t.id,
        t.task_id,
        t.project_name,
        t.title,
        t.description,
        t.task_type,
        t.priority,
        t.status,
        t.related_document_id,
        t.result_summary,
        t.metadata,
        t.created_at,
        t.updated_at,
        a.agent_id AS assignee_agent
    FROM tasks t
    LEFT JOIN agents a ON t.assignee_agent_id = a.id
    WHERE t.task_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (task_id,))
            return cur.fetchone()


def mark_task_doing(task_id: str) -> None:
    sql = """
    UPDATE tasks
    SET status = 'doing',
        started_at = COALESCE(started_at, NOW()),
        updated_at = NOW()
    WHERE task_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (task_id,))
        conn.commit()


def mark_task_done(task_id: str, result_summary: str) -> None:
    sql = """
    UPDATE tasks
    SET status = 'done',
        result_summary = %s,
        completed_at = NOW(),
        updated_at = NOW()
    WHERE task_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (result_summary, task_id))
        conn.commit()


def mark_task_blocked(task_id: str, result_summary: str) -> None:
    sql = """
    UPDATE tasks
    SET status = 'blocked',
        result_summary = %s,
        updated_at = NOW()
    WHERE task_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (result_summary, task_id))
        conn.commit()


def update_task_status(task_id: str, status: str, result_summary: str | None = None) -> None:
    if status not in {"todo", "doing", "done", "blocked", "review"}:
        raise ValueError(f"Unsupported task status: {status}")

    with get_conn() as conn:
        with conn.cursor() as cur:
            if status == "doing":
                cur.execute(
                    """
                    UPDATE tasks
                    SET status = 'doing',
                        result_summary = COALESCE(%s, result_summary),
                        started_at = COALESCE(started_at, NOW()),
                        updated_at = NOW()
                    WHERE task_id = %s
                    """,
                    (result_summary, task_id),
                )
            elif status == "done":
                cur.execute(
                    """
                    UPDATE tasks
                    SET status = 'done',
                        result_summary = COALESCE(%s, result_summary),
                        completed_at = NOW(),
                        updated_at = NOW()
                    WHERE task_id = %s
                    """,
                    (result_summary, task_id),
                )
            elif status == "blocked":
                cur.execute(
                    """
                    UPDATE tasks
                    SET status = 'blocked',
                        result_summary = COALESCE(%s, result_summary),
                        updated_at = NOW()
                    WHERE task_id = %s
                    """,
                    (result_summary, task_id),
                )
            elif status == "review":
                cur.execute(
                    """
                    UPDATE tasks
                    SET status = 'review',
                        result_summary = COALESCE(%s, result_summary),
                        updated_at = NOW()
                    WHERE task_id = %s
                    """,
                    (result_summary, task_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE tasks
                    SET status = 'todo',
                        result_summary = COALESCE(%s, result_summary),
                        completed_at = NULL,
                        updated_at = NOW()
                    WHERE task_id = %s
                    """,
                    (result_summary, task_id),
                )
        conn.commit()

def create_task(
    *,
    task_id: str,
    project_name: str,
    title: str,
    description: str,
    task_type: str,
    priority: int,
    creator_agent_id: str,
    assignee_agent_id: str,
    reviewer_agent_id: str | None = None,
    related_document_id: str | None = None,
) -> None:
    sql = """
    INSERT INTO tasks (
        task_id,
        project_name,
        title,
        description,
        task_type,
        priority,
        creator_agent_id,
        assignee_agent_id,
        reviewer_agent_id,
        related_document_id,
        status
    )
    VALUES (
        %s,
        %s,
        %s,
        %s,
        %s,
        %s,
        (SELECT id FROM agents WHERE agent_id = %s),
        (SELECT id FROM agents WHERE agent_id = %s),
        (SELECT id FROM agents WHERE agent_id = %s),
        %s,
        'todo'
    )
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    task_id,
                    project_name,
                    title,
                    description,
                    task_type,
                    priority,
                    creator_agent_id,
                    assignee_agent_id,
                    reviewer_agent_id,
                    related_document_id,
                ),
            )
        conn.commit()


def count_open_tasks(project_name: str | None = None) -> int:
    sql = """
    SELECT COUNT(*) AS cnt
    FROM tasks
    WHERE status IN ('todo', 'doing', 'blocked', 'review')
    """
    params: list[Any] = []
    if project_name is not None:
        sql += "\n      AND project_name = %s"
        params.append(project_name)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return int(row["cnt"])


def fetch_next_task_number() -> int:
    sql = """
    SELECT COUNT(*) AS cnt
    FROM tasks
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            row = cur.fetchone()
            return int(row["cnt"]) + 1


def fetch_recent_task_updates(
    project_name: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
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
