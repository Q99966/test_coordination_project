from __future__ import annotations

from datetime import datetime
import uuid

from db import (
    fetch_pending_messages,
    get_agent_by_agent_id,
    get_startup_resume,
    insert_reply_message,
    mark_message_processed,
)


def generate_message_id() -> str:
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    short = uuid.uuid4().hex[:6]
    return f"msg-{now}-{short}"


def handle_message(agent_id: str, msg: dict) -> tuple[str, str]:
    """
    返回: (reply_title, reply_content)
    这里只做最小演示，后面你再接入真实的 Codex / Gemini CLI 行为。
    """
    message_type = msg["message_type"]
    title = msg.get("title") or ""
    content = msg.get("content") or ""

    if message_type == "task_assign":
        reply_title = f"Task received: {title}"
        reply_content = (
            f"[{agent_id}] received task.\n\n"
            f"Original title: {title}\n"
            f"Original content: {content}\n\n"
            "Status: started\n"
            "Next step: begin implementation."
        )
        return reply_title, reply_content

    reply_title = f"Message processed: {title}"
    reply_content = (
        f"[{agent_id}] processed message.\n\n"
        f"Type: {message_type}\n"
        f"Title: {title}\n"
        f"Content: {content}"
    )
    return reply_title, reply_content


def run_worker(agent_id: str) -> None:
    agent = get_agent_by_agent_id(agent_id)
    if not agent:
        raise RuntimeError(f"Agent not found: {agent_id}")

    print(f"=== Agent boot: {agent['agent_id']} ===")

    resume = get_startup_resume(agent_id)
    if resume:
        print("\n--- STARTUP RESUME ---")
        print(resume["content"])
        print("----------------------\n")
    else:
        print("No startup resume found.\n")

    pending_messages = fetch_pending_messages(agent_id, limit=10)
    print(f"Pending messages: {len(pending_messages)}")

    for msg in pending_messages:
        print(f"\nProcessing {msg['message_id']} | {msg['title']}")

        reply_title, reply_content = handle_message(agent_id, msg)

        mark_message_processed(msg["message_id"])

        insert_reply_message(
            message_id=generate_message_id(),
            from_agent_id=agent_id,
            to_agent_id="codex-supervisor",
            message_type="task_update",
            title=reply_title,
            content=reply_content,
            parent_message_id=msg["message_id"],
            correlation_id=msg.get("correlation_id"),
            related_document_id=msg.get("related_document_id"),
            priority=5,
        )

        print(f"Processed and replied to {msg['message_id']}")

    print("\nDone.")


if __name__ == "__main__":
    # 先从这个开始测试
    run_worker("gemini-frontend")