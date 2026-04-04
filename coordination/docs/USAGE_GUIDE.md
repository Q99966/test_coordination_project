# Coordination 使用手册

本文档面向“直接把这个项目当工具使用”的场景，重点回答：

- 这个系统能做什么
- 日常应该怎么启动
- 长任务怎么跑
- proposal 怎么审查和落地
- 中途断网怎么恢复

如果你要看底层设计，请读 [ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md)。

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

数据库环境变量默认值见 [config.py](/home/chen/workspace/test_coordination_project/coordination/config.py)。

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

- [docs](/home/chen/workspace/test_coordination_project/coordination/docs)
  - 文档和 runbook
- [generated](/home/chen/workspace/test_coordination_project/coordination/generated)
  - 结构化产物
  - proposal 产物
- [runtime](/home/chen/workspace/test_coordination_project/coordination/runtime)
  - prompt / stdout / stderr 运行痕迹
- [samples](/home/chen/workspace/test_coordination_project/coordination/samples)
  - mock 响应

当前建议的工作规则：

- backend 产物优先落在 `generated/`
- agentic proposal 默认落在 `generated/agentic/proposals/`
- proposal 只有经过人工 promote 后才进入真实文件路径

## 4. 最常用的启动方式

### 4.1 手动运行一轮主流程

WSL:

```bash
python supervisor.py
python worker.py codex-backend
python supervisor.py
```

Windows structured worker:

```powershell
.\start_gemini_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 0
```

Windows agentic worker:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination
```

这适合：

- 单轮演示
- 手工调试
- 观察具体某个 task 的行为

### 4.2 长时间运行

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
.\start_gemini_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 15
```

Windows agentic worker:

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 15
```

## 5. 两种 agentic 运行模式

### 5.1 默认模式：proposal-only

默认就是安全模式：

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination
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
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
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

- [recover_interrupted_tasks.py](/home/chen/workspace/test_coordination_project/coordination/recover_interrupted_tasks.py)

预览：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --dry-run
```

恢复所有超过 30 分钟仍在 `doing` 的任务：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30
```

恢复某个具体任务：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --task-id task-000026
```

建议自动化时用：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30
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

- 演示流程： [DEMO_RUNBOOK.md](/home/chen/workspace/test_coordination_project/coordination/docs/DEMO_RUNBOOK.md)
- Windows worker 细节： [WINDOWS_GEMINI_WORKER.md](/home/chen/workspace/test_coordination_project/coordination/docs/WINDOWS_GEMINI_WORKER.md)
- 完整架构： [ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md)
