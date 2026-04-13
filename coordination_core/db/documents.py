from __future__ import annotations

from typing import Any, Callable, Optional

from .connection import get_conn


def document_write_needed(
    current: Optional[dict[str, Any]],
    *,
    project_name: str,
    title: str,
    document_type: str,
    storage_type: str,
    content: str,
    source_agent_id: str | None,
) -> bool:
    if not current:
        return True

    return any(
        [
            current.get("project_name") != project_name,
            current.get("title") != title,
            current.get("document_type") != document_type,
            current.get("storage_type") != storage_type,
            (current.get("content") or "") != content,
            (current.get("source_agent") or None) != source_agent_id,
        ]
    )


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
        project_name = EXCLUDED.project_name,
        title = EXCLUDED.title,
        document_type = EXCLUDED.document_type,
        storage_type = EXCLUDED.storage_type,
        content = EXCLUDED.content,
        version = documents.version + 1,
        source_agent_id = (SELECT id FROM agents WHERE agent_id = %s),
        updated_at = NOW()
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (document_id,))
            cur.execute(select_sql, (document_id,))
            current = cur.fetchone()
            if not document_write_needed(
                current,
                project_name=project_name,
                title=title,
                document_type=document_type,
                storage_type=storage_type,
                content=content,
                source_agent_id=source_agent_id,
            ):
                conn.commit()
                return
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
            if not document_write_needed(
                current,
                project_name=project_name,
                title=title,
                document_type=document_type,
                storage_type=storage_type,
                content=content,
                source_agent_id=source_agent_id,
            ):
                conn.commit()
                return current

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
