# Coordination 数据库初始化文档

本文档专门回答两个问题：

- 新项目应该怎么新建一套干净数据库
- 当前系统最少需要哪些表、索引和初始化数据

如果你只是想把工具先跑起来，请先读 [USAGE_GUIDE.md](USAGE_GUIDE.md)。

## 1. 当前推荐方式

对于当前版本，最稳的项目隔离方式是：

- 一个新项目
- 一份新的工作目录
- 一个新的 PostgreSQL 数据库
- 一个新的 `ProjectName`

也就是说，如果你要启动 `demo1`，推荐：

1. 复制当前项目目录到新工作目录。
2. 新建一个新的 PostgreSQL 数据库，例如 `coordination_demo1`。
3. 在这个新工作目录里把环境变量指向这个新库。
4. 初始化 schema 和基础 agent 数据。
5. 所有命令统一使用 `ProjectName=demo1`。

## 2. 数据库连接配置

当前项目通过环境变量读取数据库配置，位置在 [config.py](../config.py)。

需要设置：

```env
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=coordination_demo1
DB_USER=ai_collaboration
DB_PASSWORD=123456
```

最小连接自检：

```bash
python config.py
```

它会打印脱敏后的 DSN，方便你确认当前目录下的环境变量是否生效。

## 3. 推荐初始化方法

当前仓库里还没有单独维护一份建表 SQL 文件，所以最推荐的初始化方式是：

### 3.1 从一套已工作的数据库导出 schema

如果你已经有一套跑通的数据库，比如 `ai_collaboration_test`，最稳的是先导出 schema：

```bash
pg_dump -h 127.0.0.1 -p 5432 -U ai_collaboration -d ai_collaboration_test --schema-only > coordination_schema.sql
```

然后导入到新库：

```bash
psql -h 127.0.0.1 -p 5432 -U ai_collaboration -d coordination_demo1 -f coordination_schema.sql
```

最后再插入基础 agent 数据即可。

这个方法最接近你当前真实运行中的数据库结构，风险最低。

### 3.2 手工建表

如果你想从零开始手工建库，可以直接按本文档第 5 节执行 SQL。

## 4. 新库初始化顺序

建议严格按这个顺序：

1. 创建数据库
2. 创建 4 张核心表
3. 创建索引
4. 插入基础 agents
5. 可选插入 startup resume 文档
6. 运行健康检查或 supervisor 做首次自检

## 5. 当前最小 schema

下面这份 SQL 是根据当前真实数据库结构整理出的“最小可用版”，足够支撑现在这套工具运行。

### 5.1 `agents`

```sql
CREATE TABLE agents (
    id BIGSERIAL PRIMARY KEY,
    agent_id VARCHAR NOT NULL UNIQUE,
    name VARCHAR NOT NULL,
    platform VARCHAR NOT NULL,
    role VARCHAR NOT NULL,
    model VARCHAR,
    status VARCHAR NOT NULL DEFAULT 'idle',
    capabilities JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 5.2 `documents`

```sql
CREATE TABLE documents (
    id BIGSERIAL PRIMARY KEY,
    document_id VARCHAR NOT NULL UNIQUE,
    project_name VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    document_type VARCHAR NOT NULL,
    storage_type VARCHAR NOT NULL DEFAULT 'db',
    path TEXT,
    content TEXT,
    content_hash VARCHAR,
    version INTEGER NOT NULL DEFAULT 1,
    source_agent_id BIGINT REFERENCES agents(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_documents_type CHECK (
        document_type IN (
            'startup_resume',
            'spec',
            'api_contract',
            'task_note',
            'design',
            'sync_summary',
            'decision_log',
            'changelog'
        )
    )
);
```

### 5.3 `tasks`

```sql
CREATE TABLE tasks (
    id BIGSERIAL PRIMARY KEY,
    task_id VARCHAR NOT NULL UNIQUE,
    project_name VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    description TEXT,
    task_type VARCHAR NOT NULL,
    priority SMALLINT NOT NULL DEFAULT 5,
    creator_agent_id BIGINT REFERENCES agents(id),
    assignee_agent_id BIGINT REFERENCES agents(id),
    reviewer_agent_id BIGINT REFERENCES agents(id),
    related_document_id VARCHAR REFERENCES documents(document_id),
    parent_task_id BIGINT REFERENCES tasks(id),
    status VARCHAR NOT NULL DEFAULT 'todo',
    result_summary TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    CONSTRAINT chk_tasks_priority CHECK (priority >= 1 AND priority <= 9),
    CONSTRAINT chk_tasks_status CHECK (
        status IN ('todo', 'doing', 'blocked', 'review', 'done', 'cancelled')
    ),
    CONSTRAINT chk_tasks_type CHECK (
        task_type IN ('backend', 'frontend', 'review', 'sync', 'doc', 'bugfix')
    )
);
```

### 5.4 `agent_messages`

```sql
CREATE TABLE agent_messages (
    id BIGSERIAL PRIMARY KEY,
    message_id VARCHAR NOT NULL UNIQUE,
    session_id BIGINT,
    from_agent_id BIGINT REFERENCES agents(id),
    to_agent_id BIGINT REFERENCES agents(id),
    message_type VARCHAR NOT NULL,
    priority SMALLINT NOT NULL DEFAULT 5,
    title VARCHAR,
    content TEXT NOT NULL,
    content_format VARCHAR NOT NULL DEFAULT 'text',
    related_task_id BIGINT,
    related_document_id VARCHAR REFERENCES documents(document_id),
    parent_message_id VARCHAR REFERENCES agent_messages(message_id),
    correlation_id VARCHAR,
    status VARCHAR NOT NULL DEFAULT 'pending',
    requires_ack BOOLEAN NOT NULL DEFAULT FALSE,
    acked_at TIMESTAMPTZ,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    delivered_at TIMESTAMPTZ,
    processed_at TIMESTAMPTZ,
    CONSTRAINT chk_agent_messages_priority CHECK (priority >= 1 AND priority <= 9),
    CONSTRAINT chk_agent_messages_status CHECK (
        status IN ('pending', 'delivered', 'processed', 'failed', 'archived')
    ),
    CONSTRAINT chk_agent_messages_type CHECK (
        message_type IN (
            'task_assign',
            'task_update',
            'question',
            'answer',
            'doc_update',
            'decision',
            'blocked',
            'done',
            'error',
            'status'
        )
    )
);
```

## 6. 当前索引

```sql
CREATE INDEX idx_tasks_assignee_status
ON tasks (assignee_agent_id, status, priority, created_at DESC);

CREATE INDEX idx_tasks_project_status
ON tasks (project_name, status);

CREATE INDEX idx_documents_project_type
ON documents (project_name, document_type);

CREATE INDEX idx_documents_updated_at
ON documents (updated_at DESC);

CREATE INDEX idx_agent_messages_session_created
ON agent_messages (session_id, created_at DESC);

CREATE INDEX idx_agent_messages_to_status_created
ON agent_messages (to_agent_id, status, created_at DESC);
```

## 7. 必要的初始化数据

当前系统至少需要这 3 个 agent：

```sql
INSERT INTO agents (agent_id, name, platform, role, model, status, capabilities)
VALUES
(
    'codex-supervisor',
    'Codex Supervisor',
    'wsl',
    'supervisor',
    'gpt-5.4',
    'idle',
    '{"can_assign": true, "can_review": true}'::jsonb
),
(
    'codex-backend',
    'Codex Backend Engineer',
    'wsl',
    'backend_engineer',
    'gpt-5.4',
    'idle',
    '{"can_edit_docs": true, "can_code_backend": true}'::jsonb
),
(
    'gemini-frontend',
    'Gemini Frontend Engineer',
    'windows',
    'frontend_engineer',
    'gemini-cli',
    'idle',
    '{"can_sync_ui": true, "can_code_frontend": true}'::jsonb
);
```

## 8. 可选初始化数据

### 8.1 startup resume

不是强制要求，但建议预置 3 份 resume 文档：

- `codex-supervisor-startup-resume`
- `codex-backend-startup-resume`
- `gemini-frontend-startup-resume`

如果没有这些文档，系统通常仍能运行，只是开场上下文会少一些。

### 8.2 共享文档

当前 supervisor 第一次运行时会自己维护：

- `api-contract`
- `project-sync-summary`

所以这些文档不一定要手工预置。

## 9. 最小初始化后检查

数据库初始化完成后，建议按这个顺序检查：

### 9.1 看 agent 是否已插入

```bash
python - <<'PY'
from db import get_conn
with get_conn() as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT agent_id, platform, role FROM agents ORDER BY id")
        for row in cur.fetchall():
            print(row)
PY
```

### 9.2 跑一次健康检查

```bash
python check_stack_health.py --project-name demo1
```

### 9.3 跑一次 supervisor

```bash
python supervisor.py
```

如果数据库和配置没问题，supervisor 应该能正常启动并开始维护共享文档。

## 10. 新项目最短初始化命令

如果你已经有一份工作目录，下面是最短流程：

1. 创建数据库：

```sql
CREATE DATABASE coordination_demo1;
```

2. 配置环境变量：

```env
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=coordination_demo1
DB_USER=ai_collaboration
DB_PASSWORD=123456
```

3. 导入 schema 或执行本文档 SQL
4. 插入 3 个 agent
5. 运行：

```bash
python supervisor.py
python worker.py codex-backend
python check_stack_health.py --project-name demo1
```

6. Windows 侧运行：

```powershell
.\ops\start_gemini_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path> `
  -PollSeconds 0

.\ops\start_gemini_agentic_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path>
```

## 11. 当前限制

当前版本最稳的使用方式仍然是：

- 一个新项目
- 一套新数据库
- 一份新工作目录

原因是：

- task 已经支持按 `project_name` 隔离
- 但共享文档仍然偏“单项目默认值”模型

所以如果你要做真正独立的新项目，推荐继续采用“一项目一库”的方式。
