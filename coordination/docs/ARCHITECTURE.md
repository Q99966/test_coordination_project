# Coordination 项目架构文档

本文档描述当前系统的完整架构、职责边界、数据流、任务路由、安全模型和扩展点。

## 1. 设计目标

这个项目的目标不是单纯“让两个模型都能跑”，而是建立一个可控的多 agent 协作系统：

- 用数据库作为共享协议面
- 用共享工作目录作为文件产物面
- 用 supervisor 统一做编排和收敛
- 用 structured / agentic lane 分离不同风险和不同能力的任务

核心原则：

- 协议先于模型能力
- 路由先于执行
- proposal 优先于直接改真实文件
- 可恢复性优先于一次性跑通

## 2. 总体拓扑

当前系统由四个主要执行角色组成：

1. `codex-supervisor`
2. `codex-backend`
3. `gemini-frontend` structured worker
4. `gemini-frontend` agentic worker

逻辑关系如下：

```text
                  PostgreSQL
        tasks / messages / documents / state
                        |
                        v
                codex-supervisor
          seed / reroute / summarize / review
              /                         \
             /                           \
            v                             v
    codex-backend                gemini-frontend
      structured                   structured / agentic
            \                             /
             \                           /
              v                         v
               shared workspace / artifacts
```

如果你的 Markdown 查看器支持 Mermaid，可以直接看下面这张图：

```mermaid
flowchart TD
    DB[(PostgreSQL)]
    WS[(Shared Workspace)]

    SUP[codex-supervisor]
    BE[codex-backend]
    FS[gemini-frontend structured]
    FA[gemini-frontend agentic]

    DB --> SUP
    DB --> BE
    DB --> FS
    DB --> FA

    SUP --> DB
    BE --> DB
    FS --> DB
    FA --> DB

    BE --> WS
    FS --> WS
    FA --> WS
    WS --> BE
    WS --> FS
    WS --> FA

    SUP -->|seed / reroute / summary| DB
```

## 3. 两个共享面

系统不是靠“模型互相直接调用”协作，而是通过两个共享面协作。

### 3.1 协议面：PostgreSQL

数据库是主协作面，用来存：

- tasks
- agent_messages
- documents
- startup resumes

作用：

- 任务分发
- 状态同步
- 文档共享
- supervisor 汇总

### 3.2 文件面：共享工作目录

工作目录承载：

- 真实代码文件
- `generated/` 产物
- `runtime/` 调试痕迹
- agentic proposals

当前推荐状态是：

- WSL 和 Windows 指向同一个物理仓库目录

这样可以避免：

- Windows 看到 proposal，WSL 看不到
- WSL 生成 backend 产物，Windows 看不到

## 4. 主要组件

### 4.1 supervisor

文件：

- [supervisor.py](/home/chen/workspace/test_coordination_project/coordination/supervisor.py)

职责：

- 初始化共享文档
- 消费 pending `task_update`
- 生成 `project-sync-summary`
- 根据路由规则 seed follow-up task
- 在 structured worker 拒绝 agentic task 时自动 reroute

它不是执行者，而是编排者。

### 4.2 backend worker

文件：

- [worker.py](/home/chen/workspace/test_coordination_project/coordination/worker.py)

职责：

- 处理 backend contract task
- 处理 backend implementation task
- 更新 `api-contract`
- 生成 backend 产物和 implementation plan

当前 backend worker 是 structured 风格，不是 fully agentic coder。

它的优点：

- 快
- 稳
- 协议一致性高

### 4.3 structured frontend worker

文件：

- [gemini_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_worker.py)
- [start_gemini_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_worker.ps1)

职责：

- 处理 structured frontend task
- contract review
- 结构化前端实现任务
- 通过 JSON 回执写回结果

特点：

- stdin 传 prompt
- JSON-first 解析
- 默认禁止工具
- 更适合稳定、边界清楚的任务

### 4.4 agentic frontend worker

文件：

- [gemini_agentic_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_agentic_worker.py)
- [start_gemini_agentic_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_agentic_worker.ps1)

职责：

- 处理 open-ended frontend task
- 多文件 proposal
- agentic follow-up task
- 通过 adapter 写 proposal、handoff 和文档

当前默认模式：

- inspect-only
- proposal-only
- 不直接覆盖真实文件

只有显式打开 `-AllowDirectToolEdits` 时，才允许更自由的直接编辑路径。

## 5. 任务模型

任务核心字段：

- `task_id`
- `title`
- `description`
- `task_type`
- `status`
- `assignee_agent`
- `related_document_id`

当前任务状态常见值：

- `todo`
- `doing`
- `done`
- `blocked`
- `review`

## 6. 路由模型

文件：

- [task_routing.py](/home/chen/workspace/test_coordination_project/coordination/task_routing.py)

系统不是直接依赖 `task_type` 做细粒度路由，而是通过 route marker 编码更多语义。

当前关键 route：

- `backend_contract`
- `backend_implementation`
- `frontend_structured_contract`
- `frontend_structured_implementation`
- `frontend_agentic`

这些 route 通过 description marker 进入任务，例如：

```text
[route:frontend_agentic]
```

## 7. structured / agentic 双 lane

这是当前架构里最重要的设计之一。

### 7.1 structured lane

适合：

- contract drafting / review
- 稳定的实现 stub
- 格式清楚的任务

特点：

- 快
- 输出更稳定
- 容易校验
- 更适合自动化

### 7.2 agentic lane

适合：

- 开放式探索
- 多文件前端方案
- proposal 生成
- 复杂改动的先行设计

特点：

- 更灵活
- 更慢
- 风险更高
- 默认需要 proposal 审批闸门

## 8. reroute 机制

当前 supervisor 已实现一条窄而明确的自动 reroute 规则：

1. structured worker 收到一个 `frontend_agentic` 任务
2. structured worker 不执行，返回 `blocked`
3. supervisor 读取该 `task_update`
4. supervisor 创建 `[agentic follow-up]`
5. agentic worker 只消费 follow-up

这样形成：

```text
source task -> blocked -> follow-up -> agentic execution
```

这避免了：

- structured worker 假装自己能做开放任务
- agentic worker 重复消费 source task

## 9. proposal-only 安全模型

当前 agentic 默认安全模型是：

- 可以 inspect
- 不直接改真实 repo 文件
- 最终 code artifact 写到 `generated/agentic/proposals/...`

因此系统形成一个很清晰的链：

```text
agentic task
-> proposal artifact
-> 人工审查
-> promote
-> 真实文件
```

这是当前最重要的安全边界。

对应流程图如下：

```mermaid
flowchart LR
    T[Agentic task] --> P[Proposal artifact]
    P --> R[Human review]
    R --> M[promote_agentic_proposal.py]
    M --> F[Real repo files]
```

## 10. proposal promote 机制

文件：

- [promote_agentic_proposal.py](/home/chen/workspace/test_coordination_project/coordination/promote_agentic_proposal.py)

作用：

- 把 `generated/agentic/proposals/...` 映射回真实路径
- 支持 `--dry-run`
- 限制目标路径，避免随意写入

这相当于“人工批准闸门”。

## 11. 共享文档模型

关键共享文档包括：

- `api-contract`
- `backend-implementation-plan`
- `frontend-implementation-plan`
- `integration-review-package`
- `project-sync-summary`
- `frontend-agentic-handoff`

其中：

- `api-contract` 是核心协议文档
- `project-sync-summary` 是 supervisor 的状态收敛面

当前架构中，agentic lane 默认不允许直接覆盖核心共享文档；如果模型试图写核心文档，会被重定向到 handoff 文档。

## 12. 运行痕迹与可观测性

运行痕迹目录：

- [runtime](/home/chen/workspace/test_coordination_project/coordination/runtime)

structured worker：

- `runtime/gemini_worker/<task_id>/prompt.txt`
- `runtime/gemini_worker/<task_id>/stdout.txt`
- `runtime/gemini_worker/<task_id>/stderr.txt`

agentic worker：

- `runtime/gemini_agentic_worker/<task_id>/prompt.txt`
- `runtime/gemini_agentic_worker/<task_id>/stdout.txt`
- `runtime/gemini_agentic_worker/<task_id>/stderr.txt`

这让系统具备：

- 可回放
- 可排错
- 可审计

## 13. 中断恢复模型

文件：

- [recover_interrupted_tasks.py](/home/chen/workspace/test_coordination_project/coordination/recover_interrupted_tasks.py)

目标：

- 恢复卡在 `doing` 的任务

当前恢复规则：

- 默认超过一定时间仍为 `doing`
- 就可重置为 `todo` 或 `blocked`

推荐自动化阈值：

- `30` 分钟

这是当前系统“可长期运行”的关键补丁之一。

## 14. 完整生命周期

一个任务的典型生命周期是：

1. seed task
2. worker 读取任务
3. 标记 `doing`
4. 执行
5. 写 `task_update`
6. 写文档 / 产物 / proposal
7. 标记 `done` 或 `blocked`
8. supervisor 消费 update
9. summary 更新
10. 必要时 reroute

对于 agentic proposal，生命周期还会多两步：

11. proposal 审查
12. proposal promote

Mermaid 版本：

```mermaid
flowchart TD
    A[Seed task] --> B[Worker picks task]
    B --> C[Mark doing]
    C --> D[Execute]
    D --> E[Write task_update]
    E --> F[Write documents or artifacts]
    F --> G[Mark done or blocked]
    G --> H[Supervisor consumes update]
    H --> I[Refresh project-sync-summary]
    I --> J{Need reroute?}
    J -- Yes --> K[Create follow-up task]
    J -- No --> L[Stop]
    K --> B

    F --> P{Agentic proposal?}
    P -- Yes --> Q[Proposal review]
    Q --> R[Proposal promote]
    R --> S[Real repo files]
    P -- No --> G
```

## 15. 自动化建议

这个系统最合理的自动化方式不是“模型互相直接调用”，而是：

- supervisor 常驻
- backend worker 常驻
- structured worker 常驻轮询
- agentic worker 常驻轮询
- recovery 脚本定时巡检
- proposal 保持人工 promote

推荐常驻组合：

WSL:

```bash
python supervisor.py
python worker.py codex-backend
```

Windows:

```powershell
.\start_gemini_worker.ps1 -ProjectName voice-assistant -Workspace <repo> -PollSeconds 15
.\start_gemini_agentic_worker.ps1 -ProjectName voice-assistant -Workspace <repo> -PollSeconds 15
```

定时恢复：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30
```

## 16. 当前边界

当前系统已经是可用工具，但仍有明确边界：

- backend lane 仍偏 structured，不是 fully autonomous backend coder
- agentic lane 默认更适合 proposal，而不是无审查直接改代码
- 复杂任务仍建议拆任务，不建议单 task 长时间运行

所以当前更准确的定位是：

> 一个可以稳定使用的双 AI 协作开发工具原型，已经具备实用工作流，但仍保留必要的审批和安全边界。

## 17. 后续扩展方向

如果后面要继续升级，最自然的方向是：

1. 给 structured / agentic lane 增加更明确的运行模式开关
2. 让 summary 更像运维面板
3. 增加 proposal 批量 promote / reject 工具
4. 增加更细的目录 ownership 规则
5. 把 backend lane 逐步升级为更强的真实编码 worker
