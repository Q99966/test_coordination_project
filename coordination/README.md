# Coordination Prototype

一个基于 PostgreSQL 协议面的双 AI 协作工具。

当前默认协作形态：

- WSL 侧运行 `codex-supervisor` 和 `codex-backend`
- Windows 侧运行 `gemini-frontend`
- supervisor 负责编排、总结、reroute
- frontend 分成 `structured` 和 `agentic` 两条执行 lane
- agentic 默认走 proposal-only，再人工 promote 到真实文件

## 快速开始

先看这两份文档：

- 使用手册： [docs/USAGE_GUIDE.md](/home/chen/workspace/test_coordination_project/coordination/docs/USAGE_GUIDE.md)
- 完整架构： [docs/ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md)

如果你要直接跑一轮：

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

## 推荐工作流

当前推荐的默认使用方式是：

1. 用 supervisor 或 seed 脚本创建任务
2. structured lane 先处理 contract / 稳定实现任务
3. agentic lane 默认输出 proposal
4. 人工审核 `generated/agentic/proposals/...`
5. 用 [promote_agentic_proposal.py](/home/chen/workspace/test_coordination_project/coordination/promote_agentic_proposal.py) 落地真实文件
6. 用 [recover_interrupted_tasks.py](/home/chen/workspace/test_coordination_project/coordination/recover_interrupted_tasks.py) 处理断网或中断恢复

这比一开始就放开 agentic 直接改真实文件更稳。

## 常用入口

核心执行文件：

- [supervisor.py](/home/chen/workspace/test_coordination_project/coordination/supervisor.py): supervisor / summary / reroute
- [worker.py](/home/chen/workspace/test_coordination_project/coordination/worker.py): WSL backend worker
- [gemini_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_worker.py): Windows structured frontend worker
- [gemini_agentic_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_agentic_worker.py): Windows agentic frontend worker
- [demo_server.py](/home/chen/workspace/test_coordination_project/coordination/demo_server.py): DB-backed demo server

常用辅助脚本：

- [start_gemini_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_worker.ps1): structured worker launcher
- [start_gemini_agentic_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_agentic_worker.ps1): agentic worker launcher
- [run_wsl_stack.sh](/home/chen/workspace/test_coordination_project/coordination/run_wsl_stack.sh): 一键启动 WSL supervisor + backend worker
- [stop_wsl_stack.sh](/home/chen/workspace/test_coordination_project/coordination/stop_wsl_stack.sh): 一键停止 WSL stack
- [run_windows_stack.ps1](/home/chen/workspace/test_coordination_project/coordination/run_windows_stack.ps1): 一键启动 Windows structured + agentic workers
- [stop_windows_stack.ps1](/home/chen/workspace/test_coordination_project/coordination/stop_windows_stack.ps1): 一键停止 Windows stack
- [check_stack_health.py](/home/chen/workspace/test_coordination_project/coordination/check_stack_health.py): stack 健康检查
- [seed_simple_fullstack_test.py](/home/chen/workspace/test_coordination_project/coordination/seed_simple_fullstack_test.py): fullstack test v2 seed
- [reset_simple_fullstack_test.py](/home/chen/workspace/test_coordination_project/coordination/reset_simple_fullstack_test.py): fullstack test reset
- [check_simple_fullstack_test.py](/home/chen/workspace/test_coordination_project/coordination/check_simple_fullstack_test.py): fullstack test checker
- [promote_agentic_proposal.py](/home/chen/workspace/test_coordination_project/coordination/promote_agentic_proposal.py): proposal promote
- [recover_interrupted_tasks.py](/home/chen/workspace/test_coordination_project/coordination/recover_interrupted_tasks.py): interrupted task recovery

## 文档入口

- [docs/USAGE_GUIDE.md](/home/chen/workspace/test_coordination_project/coordination/docs/USAGE_GUIDE.md): 面向使用者的完整手册
- [docs/ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md): 面向维护者的完整架构说明
- [docs/OPERATIONS.md](/home/chen/workspace/test_coordination_project/coordination/docs/OPERATIONS.md): 常驻运行、恢复与排障
- [docs/FAQ.md](/home/chen/workspace/test_coordination_project/coordination/docs/FAQ.md): 常见问题与踩坑排查
- [docs/DEMO_RUNBOOK.md](/home/chen/workspace/test_coordination_project/coordination/docs/DEMO_RUNBOOK.md): 演示与验证流程
- [docs/WINDOWS_GEMINI_WORKER.md](/home/chen/workspace/test_coordination_project/coordination/docs/WINDOWS_GEMINI_WORKER.md): Windows worker 细节

## 目录约定

- [docs](/home/chen/workspace/test_coordination_project/coordination/docs): 文档
- [samples](/home/chen/workspace/test_coordination_project/coordination/samples): mock 响应
- [generated](/home/chen/workspace/test_coordination_project/coordination/generated): 结构化产物与 proposal
- [runtime](/home/chen/workspace/test_coordination_project/coordination/runtime): prompt/stdout/stderr 运行痕迹

共享工作目录建议：

- WSL 和 Windows 指向同一个物理仓库目录
- agentic 默认写 proposal，不直接覆盖真实文件
- 新 agentic 产物优先放在 `generated/agentic/`
- 核心共享文档如 `api-contract` 默认对 agentic lane 只读

## 常驻启动建议

WSL 启动并立即做本平台健康检查：

```bash
RUN_HEALTH_CHECK=1 ./run_wsl_stack.sh
```

Windows 启动并立即做本平台健康检查：

```powershell
.\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -RunHealthCheck
```
