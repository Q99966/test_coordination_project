from __future__ import annotations

from typing import Any, Optional

from .connection import get_conn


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
