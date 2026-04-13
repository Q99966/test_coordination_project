---
使用codex实现的一个ai协作工具
---

# Coordination Prototype

一个基于 PostgreSQL 协议面的双 AI 协作工具。

当前默认协作形态：

- WSL 侧运行 `codex-supervisor` 和 `codex-backend`
- Windows 侧运行 `gemini-frontend`
- supervisor 负责编排、总结、reroute
- frontend 分成 `structured` 和 `agentic` 两条执行 lane
- agentic 默认走 proposal-only，再人工 promote 到真实文件
- supervisor 主要依据 `tasks`、`documents`、`agent_messages` 编排，不再把本地代码文件是否存在作为派活前置条件

## 快速开始

先看这两份文档：

- 使用手册： [docs/USAGE_GUIDE.md](docs/USAGE_GUIDE.md)
- 完整架构： [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

先准备数据库环境变量：

```bash
cp .env.example .env
```

然后按你的 PostgreSQL 实例修改 `.env`，或者直接导出对应的 `DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD` 环境变量。

如果你要直接跑一轮：

WSL:

```bash
python supervisor.py
python worker.py codex-backend
python supervisor.py
```

Windows structured worker:

```powershell
.\ops\start_gemini_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace <workspace-path> `
  -PollSeconds 0
```

Windows agentic worker:

```powershell
.\ops\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace <workspace-path>
```

## 操作速查

### 日常启动

常驻模式：

WSL:

```bash
RUN_HEALTH_CHECK=1 ./ops/run_wsl_stack.sh
```

Windows:

```powershell
.\ops\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace <workspace-path> `
  -RunHealthCheck
```

手工单轮模式：

WSL:

```bash
python supervisor.py
python worker.py codex-backend
python supervisor.py
```

Windows:

```powershell
.\ops\start_gemini_worker.ps1 -ProjectName voice-assistant -Workspace <workspace-path> -PollSeconds 0
.\ops\start_gemini_agentic_worker.ps1 -ProjectName voice-assistant -Workspace <workspace-path>
```

### 长任务怎么跑

- 默认让 structured worker 正常执行。
- 默认让 agentic worker 保持 proposal-only，不要默认开 `-AllowDirectToolEdits`。
- 长任务优先走 proposal -> review -> promote，而不是直接落真实文件。

### proposal 什么时候 promote

满足这三个条件再 promote：

1. proposal 文件路径正确。
2. proposal 内容已经审过。
3. 当前 task update 已被 supervisor 吸收，系统状态已收敛。

先 dry-run：

```bash
python promote_agentic_proposal.py generated/agentic/proposals/frontend/index.html --dry-run
```

确认后再正式 apply：

```bash
python promote_agentic_proposal.py generated/agentic/proposals/frontend/index.html
```

### 出问题先看什么

先看总健康状态：

```bash
python check_stack_health.py --project-name voice-assistant
```

常驻模式再看严格版：

```bash
python check_stack_health.py --project-name voice-assistant --require-processes
```

再看任务状态：

```bash
python - <<'PY'
from db import fetch_all_tasks
from task_routing import detect_route
for row in fetch_all_tasks(limit=200, project_name='voice-assistant'):
    if row['status'] in {'todo', 'doing', 'blocked', 'review'}:
        print(row['task_id'], row['status'], row.get('assignee_agent'), detect_route(row), row['title'])
PY
```

如果 task 卡在 `doing`，先 dry-run 恢复：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 --dry-run
```

## 推荐工作流

当前推荐的默认使用方式是：

1. 用 supervisor 或 seed 脚本创建任务
2. structured lane 先处理 contract / 稳定实现任务
3. agentic lane 默认输出 proposal
4. 人工审核 `generated/agentic/proposals/...`
5. 用 [promote_agentic_proposal.py](promote_agentic_proposal.py) 落地真实文件
6. 用 [recover_interrupted_tasks.py](recover_interrupted_tasks.py) 处理断网或中断恢复

这比一开始就放开 agentic 直接改真实文件更稳。

## 常用入口

核心执行文件：

- [supervisor.py](supervisor.py): supervisor / summary / reroute
- [worker.py](worker.py): WSL backend worker
- [gemini_worker.py](gemini_worker.py): Windows structured frontend worker
- [gemini_agentic_worker.py](gemini_agentic_worker.py): Windows agentic frontend worker
- [demo_server.py](demo_server.py): DB-backed demo server

常用辅助脚本：

- [start_gemini_worker.ps1](ops/start_gemini_worker.ps1): structured worker launcher
- [start_gemini_agentic_worker.ps1](ops/start_gemini_agentic_worker.ps1): agentic worker launcher
- [run_wsl_stack.sh](ops/run_wsl_stack.sh): 一键启动 WSL supervisor + backend worker
- [stop_wsl_stack.sh](ops/stop_wsl_stack.sh): 一键停止 WSL stack
- [run_windows_stack.ps1](ops/run_windows_stack.ps1): 一键启动 Windows structured + agentic workers
- [stop_windows_stack.ps1](ops/stop_windows_stack.ps1): 一键停止 Windows stack
- [check_stack_health.py](check_stack_health.py): stack 健康检查
- [seed_project_brief.py](seed_project_brief.py): 写入项目 brief 并创建首批任务
  默认只创建 backend contract 任务，frontend contract review 由 supervisor 在 backend draft 后补充
- [seed_simple_fullstack_test.py](seed_simple_fullstack_test.py): fullstack test v2 seed
- [reset_simple_fullstack_test.py](reset_simple_fullstack_test.py): fullstack test reset
- [check_simple_fullstack_test.py](check_simple_fullstack_test.py): fullstack test checker
- [promote_agentic_proposal.py](promote_agentic_proposal.py): proposal promote
- [recover_interrupted_tasks.py](recover_interrupted_tasks.py): interrupted task recovery

## 文档入口

- [docs/USAGE_GUIDE.md](docs/USAGE_GUIDE.md): 面向使用者的完整手册
- [docs/DATABASE_SETUP.md](docs/DATABASE_SETUP.md): 新项目建库、建表与初始化数据
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): 面向维护者的完整架构说明
- [docs/OPERATIONS.md](docs/OPERATIONS.md): 常驻运行、恢复与排障
- [docs/FAQ.md](docs/FAQ.md): 常见问题与踩坑排查
- [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md): 演示与验证流程
- [docs/WINDOWS_GEMINI_WORKER.md](docs/WINDOWS_GEMINI_WORKER.md): Windows worker 细节

## 目录约定

- [docs](docs): 文档
- [samples](samples): mock 响应
- [generated](generated): 结构化产物与 proposal
- [runtime](runtime): prompt/stdout/stderr 运行痕迹

共享工作目录建议：

- WSL 和 Windows 指向同一个物理仓库目录
- agentic 默认写 proposal，不直接覆盖真实文件
- 新 agentic 产物优先放在 `generated/agentic/`
- 核心共享文档如 `api-contract` 默认对 agentic lane 只读

## 常驻启动建议

WSL 启动并立即做本平台健康检查：

```bash
RUN_HEALTH_CHECK=1 ./ops/run_wsl_stack.sh
```

Windows 启动并立即做本平台健康检查：

```powershell
.\ops\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace <workspace-path> `
  -RunHealthCheck
```
