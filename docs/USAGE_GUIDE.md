# Coordination 使用手册

本文档面向“直接把这个项目当工具使用”的场景，重点回答：

- 这个系统能做什么
- 日常应该怎么启动
- 长任务怎么跑
- proposal 怎么审查和落地
- 中途断网怎么恢复

如果你要看底层设计，请读 [ARCHITECTURE.md](ARCHITECTURE.md)。

如果你正在准备新项目数据库，请同时参考 [DATABASE_SETUP.md](DATABASE_SETUP.md)。

## 1. 工具定位

这是一个基于 PostgreSQL 协议面的双 AI 协作工具。

当前默认角色分工是：

- `codex-supervisor`
  - 负责任务编排
  - 处理 `task_update`
  - 维护共享文档
  - 生成 `project-sync-summary`
- `codex-backend`
  - 负责后端 contract / implementation 任务
- `gemini-frontend`
  - 负责前端 structured 任务
  - 负责前端 agentic proposal 任务

系统默认采用“双 lane 前端执行”：

- `structured`
  - 快
  - 稳
  - 适合 contract review、实现 stub、结构化交付
- `agentic`
  - 更开放
  - 默认 proposal-only
  - 适合多文件探索和前端方案生成

## 2. 运行前提

需要同时满足：

- PostgreSQL 可用
- WSL 和 Windows 都能访问同一个仓库目录
- Windows 已安装 Gemini CLI
- WSL 与 Windows 使用同一组数据库环境变量

数据库环境变量默认值见 [config.py](../config.py)。

最小自检：

WSL:

```bash
python -m py_compile config.py db.py supervisor.py worker.py gemini_worker.py gemini_agentic_worker.py
```

Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -U pip
pip install -r requirements.txt
gemini --help
```

## 3. 目录约定

最重要的目录是：

- [docs](../docs)
  - 文档和 runbook
- [generated](../generated)
  - 结构化产物
  - proposal 产物
- [runtime](../runtime)
  - prompt / stdout / stderr 运行痕迹
- [samples](../samples)
  - mock 响应

当前建议的工作规则：

- backend 产物优先落在 `generated/`
- agentic proposal 默认落在 `generated/agentic/proposals/`
- proposal 只有经过人工 promote 后才进入真实文件路径

## 4. 最常用的启动方式

### 4.1 新项目初始化

当前版本最稳的项目隔离方式是：

- 一个新项目
- 一份新的工作目录
- 一个新的 PostgreSQL 数据库
- 一个新的 `ProjectName`

也就是说，如果你要做 `demo1`，推荐这样准备：

1. 复制当前项目目录到新的工作目录。
2. 新建一个干净的 PostgreSQL 数据库，例如 `coordination_demo1`。
3. 在新工作目录里把数据库连接配置指向这个新库。
4. 用当前项目已有的 schema 初始化方式，把基础表和初始化数据建到新库里。
5. 后续所有命令统一使用同一个 `ProjectName`，例如 `demo1`。

为什么推荐这样做：

- 当前系统的 task 已经支持按 `project_name` 分组。
- 但共享文档仍然偏“单项目默认值”设计。
- 所以“新项目一库”是当前最稳、最省事的独立运行方式。

初始化完成后，推荐先做最小自检：

```bash
python check_stack_health.py --project-name demo1
```

然后再启动 worker。

如果你想把“用户给主管的第一段项目描述”直接写进系统，并自动创建第一批任务，推荐用：

```bash
python seed_project_brief.py \
  --project-name demo1 \
  --brief-text "pc端语音助手，需要一个客户端、一个前端和一个服务端。先做最小可运行原型。"
```

这个脚本会做两件事：

- 写入 `demo1-project-brief`
- 默认只创建首批 backend contract 任务

frontend contract review 由 supervisor 在 backend draft 完成后按标准模板补充。这样可以避免出现两条含义接近、但标题不同的前端 contract 任务。

如果你更喜欢从文件读取 brief：

```bash
python seed_project_brief.py \
  --project-name demo1 \
  --brief-file brief.md
```

如果你确实想在项目 brief 阶段就额外创建一条前端预审任务，再显式加：

```bash
python seed_project_brief.py \
  --project-name demo1 \
  --brief-file brief.md \
  --seed-frontend-brief-task
```

### 4.2 新项目最小模板

如果你准备复制一份当前项目作为下一个新项目实例，建议至少保留下面这些文件和目录。

#### 核心运行文件

- [supervisor.py](../supervisor.py)
  - supervisor 主入口
  - 负责任务编排、update 吸收、summary 刷新、reroute
- [worker.py](../worker.py)
  - WSL 侧 backend worker
  - 负责 backend contract / implementation 任务
- [gemini_worker.py](../gemini_worker.py)
  - Windows structured frontend worker 主逻辑
- [gemini_agentic_worker.py](../gemini_agentic_worker.py)
  - Windows agentic frontend worker 主逻辑
- [task_routing.py](../task_routing.py)
  - route marker、structured/agentic lane 判断、follow-up 判断
- [db.py](../db.py)
  - PostgreSQL 访问层
  - task/document/message 的读写入口
- [config.py](../config.py)
  - 数据库环境变量和 DSN 配置
- [requirements.txt](../requirements.txt)
  - Python 依赖

#### 启动与运维脚本

- [start_gemini_worker.ps1](../ops/start_gemini_worker.ps1)
  - 单次或轮询启动 structured worker
- [start_gemini_agentic_worker.ps1](../ops/start_gemini_agentic_worker.ps1)
  - 单次或轮询启动 agentic worker
- [run_wsl_stack.sh](../ops/run_wsl_stack.sh)
  - 一键启动 WSL 侧 supervisor + backend worker
- [stop_wsl_stack.sh](../ops/stop_wsl_stack.sh)
  - 一键停止 WSL 侧常驻进程
- [run_windows_stack.ps1](../ops/run_windows_stack.ps1)
  - 一键启动 Windows structured + agentic workers
- [stop_windows_stack.ps1](../ops/stop_windows_stack.ps1)
  - 一键停止 Windows 侧常驻进程
- [check_stack_health.py](../check_stack_health.py)
  - 栈级健康检查
  - 看 pid、summary、proposal、stale task
- [recover_interrupted_tasks.py](../recover_interrupted_tasks.py)
  - 断网、CLI 崩溃、中断后的 `doing -> todo` 恢复脚本
- [promote_agentic_proposal.py](../promote_agentic_proposal.py)
  - 把 `generated/agentic/proposals/...` 里的 proposal 落到真实文件

#### 文档与样例

- [README.md](../README.md)
  - 项目首页
  - 快速开始和操作速查
- [docs](../docs)
  - 使用、架构、运维、FAQ、数据库初始化文档
- [samples](../samples)
  - mock 响应与调试样例

#### 必须保留的工作目录

- [generated](../generated)
  - backend artifact、frontend structured artifact、agentic proposal 的公共产物区
- [runtime](../runtime)
  - prompt、stdout、stderr、ops pid/log 的运行痕迹目录

建议做法：

- 保留 `generated/` 和 `runtime/` 目录本身
- 清掉旧项目留下的具体产物和运行痕迹

#### 可选保留

- [demo_server.py](../demo_server.py)
  - 如果你还想保留 DB-backed demo server，就保留
- [demo_frontend.html](../demo_frontend.html)
  - 旧版单文件 demo 前端
  - 如果新项目不再需要这个历史 demo，可以不带
- [frontend](../frontend)
  - 当前前端多文件实验目录
  - 如果你下个项目想复用这个目录组织方式，可以保留
- [seed_simple_fullstack_test.py](../seed_simple_fullstack_test.py)
  - fullstack 测试任务 seed 脚本
- [reset_simple_fullstack_test.py](../reset_simple_fullstack_test.py)
  - fullstack 测试 reset 脚本
- [check_simple_fullstack_test.py](../check_simple_fullstack_test.py)
  - fullstack 测试 checker
- [seed_agentic_frontend_task.py](../seed_agentic_frontend_task.py)
  - 单独测试 agentic frontend lane 的 seed 脚本

#### 一般不需要带走

- `__pycache__/`
  - Python 编译缓存
- `runtime/` 下旧的 task 运行痕迹
  - 例如旧的 `stdout.txt`、`stderr.txt`、`prompt.txt`
- `generated/` 下旧项目遗留产物
  - 例如旧 proposal、旧 demo stub

#### 最小模板总结

如果你只想保留“足够起一个新项目实例”的最小模板，至少带走：

- 核心运行文件
- 启动与运维脚本
- `README.md`
- `docs/`
- `samples/`
- 空的 `generated/`
- 空的 `runtime/`

### 4.3 手动运行一轮主流程

WSL:

```bash
python supervisor.py
python worker.py codex-backend
python supervisor.py
```

Windows structured worker:

```powershell
.\ops\start_gemini_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path> `
  -PollSeconds 0
```

Windows agentic worker:

```powershell
.\ops\start_gemini_agentic_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path>
```

这适合：

- 单轮演示
- 手工调试
- 观察具体某个 task 的行为
- 刚初始化完一个新项目实例

### 4.4 长时间运行

如果你想把它当工具常驻运行，更推荐：

WSL:

```bash
python supervisor.py
```

backend worker:

```bash
python worker.py codex-backend
```

Windows structured worker:

```powershell
.\ops\start_gemini_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path> `
  -PollSeconds 15
```

Windows agentic worker:

```powershell
.\ops\start_gemini_agentic_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path> `
  -PollSeconds 15
```

## 5. 两种 agentic 运行模式

### 5.1 默认模式：proposal-only

默认就是安全模式：

```powershell
.\ops\start_gemini_agentic_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path>
```

特点：

- Gemini 可以读文件
- 不能直接工具改真实工作区文件
- adapter 会把结果写成 proposal
- proposal 落到 `generated/agentic/proposals/...`

适合：

- 长任务
- 不想一直盯着批准
- 先生成方案再人工审核

### 5.2 显式放开：允许直接改文件

只有在你明确想放开时才用：

```powershell
.\ops\start_gemini_agentic_worker.ps1 `
  -ProjectName demo1 `
  -Workspace <workspace-path> `
  -AllowDirectToolEdits
```

特点：

- 允许更自由的 workspace 编辑
- 风险更高
- 更适合你明确知道要让 Gemini 直接落代码的场景

## 6. proposal 的审查与落地

默认 proposal 产物在：

- `generated/agentic/proposals/frontend/index.html`
- `generated/agentic/proposals/frontend/styles/app.css`
- `generated/agentic/proposals/frontend/js/app.js`

先 dry-run：

```powershell
python .\promote_agentic_proposal.py .\generated\agentic\proposals\frontend\index.html --dry-run
```

确认目标路径正确后再正式应用：

```powershell
python .\promote_agentic_proposal.py .\generated\agentic\proposals\frontend\index.html
python .\promote_agentic_proposal.py .\generated\agentic\proposals\frontend\styles\app.css
python .\promote_agentic_proposal.py .\generated\agentic\proposals\frontend\js\app.js
```

这是当前推荐的前端落地方式：

- 先 proposal
- 再人工 promote
- 最后再把真实文件纳入运行或测试

## 7. 中断恢复

如果中途断网、CLI 崩掉、worker 被杀，最常见情况是：

- task 卡在 `doing`

恢复脚本是：

- [recover_interrupted_tasks.py](../recover_interrupted_tasks.py)

预览：

```bash
python recover_interrupted_tasks.py --project-name demo1 --dry-run
```

恢复所有超过 30 分钟仍在 `doing` 的任务：

```bash
python recover_interrupted_tasks.py --project-name demo1 --stale-minutes 30
```

恢复某个具体任务：

```bash
python recover_interrupted_tasks.py --project-name demo1 --task-id task-000026
```

建议自动化时用：

```bash
python recover_interrupted_tasks.py --project-name demo1 --stale-minutes 30
```

## 8. 标准检查命令

### 8.1 看当前项目状态

```bash
python supervisor.py
```

### 8.2 看完整测试是否通过

```bash
python check_simple_fullstack_test.py
```

如果前端 proposal 已经 promote 到真实文件：

```bash
python check_simple_fullstack_test.py --require-promoted-files
```

### 8.3 看 proposal 是否生成

Windows:

```powershell
Get-ChildItem .\generated\agentic\proposals -Recurse
```

WSL:

```bash
find generated/agentic/proposals -type f
```

### 8.4 看某个任务的原始输出

Structured:

```powershell
Get-Content .\runtime\gemini_worker\task-000021\stdout.txt
Get-Content .\runtime\gemini_worker\task-000021\stderr.txt
```

Agentic:

```powershell
Get-Content .\runtime\gemini_agentic_worker\task-000030\stdout.txt
Get-Content .\runtime\gemini_agentic_worker\task-000030\stderr.txt
```

## 9. 推荐工作方式

如果你是“把它当工具直接用”的用户，建议默认采用这个节奏：

1. 用 `supervisor.py` 和 seed 脚本生成任务
2. structured lane 先处理 contract / 稳定任务
3. agentic lane 默认跑 proposal-only
4. 审核 proposal
5. 用 `promote_agentic_proposal.py` 正式落地
6. 用 `recover_interrupted_tasks.py` 做异常恢复

这个节奏比“让 agentic worker 一开始就直接改所有真实文件”更稳，也更容易长期使用。

## 10. 进一步阅读

- 演示流程： [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md)
- Windows worker 细节： [WINDOWS_GEMINI_WORKER.md](WINDOWS_GEMINI_WORKER.md)
- 完整架构： [ARCHITECTURE.md](ARCHITECTURE.md)
