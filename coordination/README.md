# Coordination Prototype

This repository is a dual-AI coordination prototype built around a shared PostgreSQL protocol.

## Root Entry Points

- [supervisor.py](/home/chen/workspace/test_coordination_project/coordination/supervisor.py): project supervisor and summarizer
- [worker.py](/home/chen/workspace/test_coordination_project/coordination/worker.py): WSL backend worker
- [gemini_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_worker.py): Windows structured frontend worker
- [gemini_agentic_worker.py](/home/chen/workspace/test_coordination_project/coordination/gemini_agentic_worker.py): Windows agentic frontend worker
- [demo_server.py](/home/chen/workspace/test_coordination_project/coordination/demo_server.py): DB-backed demo HTTP server
- [demo_frontend.html](/home/chen/workspace/test_coordination_project/coordination/demo_frontend.html): browser demo console

## Support Files

- [start_gemini_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_worker.ps1): structured worker launcher
- [start_gemini_agentic_worker.ps1](/home/chen/workspace/test_coordination_project/coordination/start_gemini_agentic_worker.ps1): agentic worker launcher
- [seed_agentic_frontend_task.py](/home/chen/workspace/test_coordination_project/coordination/seed_agentic_frontend_task.py): seed a primary-project agentic frontend task
- [seed_simple_fullstack_test.py](/home/chen/workspace/test_coordination_project/coordination/seed_simple_fullstack_test.py): seed a controlled simple fullstack workflow test
- [reset_simple_fullstack_test.py](/home/chen/workspace/test_coordination_project/coordination/reset_simple_fullstack_test.py): reset the controlled simple fullstack workflow test for reruns
- [check_simple_fullstack_test.py](/home/chen/workspace/test_coordination_project/coordination/check_simple_fullstack_test.py): check the controlled simple fullstack workflow test status
- [recover_interrupted_tasks.py](/home/chen/workspace/test_coordination_project/coordination/recover_interrupted_tasks.py): recover tasks stuck in `doing` after interrupted worker runs
- [promote_agentic_proposal.py](/home/chen/workspace/test_coordination_project/coordination/promote_agentic_proposal.py): promote a proposal artifact from `generated/agentic/proposals/` into a real repo path
- [requirements.txt](/home/chen/workspace/test_coordination_project/coordination/requirements.txt): Windows Python dependency baseline

## Directories

- [docs](/home/chen/workspace/test_coordination_project/coordination/docs): runbooks and architecture notes
- [samples](/home/chen/workspace/test_coordination_project/coordination/samples): mock Gemini responses for adapter testing
- [generated](/home/chen/workspace/test_coordination_project/coordination/generated): generated code artifacts
- [runtime](/home/chen/workspace/test_coordination_project/coordination/runtime): prompt/stdout/stderr execution traces

## Shared Workspace Conventions

- WSL Codex and Windows Gemini workers should point at the same physical repo when possible.
- Existing repo files may be edited in place by the appropriate lane.
- New agentic artifacts should default to `generated/agentic/` unless the task is intentionally creating files under `frontend/`, `backend/`, or another existing app-owned path.
- The agentic worker now defaults to inspect-only / proposal-only mode. In this mode, adapter-written code artifacts are redirected into `generated/agentic/` instead of overwriting existing repo files.
- Direct tool edits should be enabled explicitly when you really want Gemini CLI to modify workspace files itself.
- Core shared documents such as `api-contract` are read-only for the agentic lane unless the supervisor explicitly routes a contract-authoring task.

## Recommended Starting Points

- 使用手册： [docs/USAGE_GUIDE.md](/home/chen/workspace/test_coordination_project/coordination/docs/USAGE_GUIDE.md)
- 完整架构： [docs/ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md)
- Demo procedure: [docs/DEMO_RUNBOOK.md](/home/chen/workspace/test_coordination_project/coordination/docs/DEMO_RUNBOOK.md)
- Windows worker architecture: [docs/WINDOWS_GEMINI_WORKER.md](/home/chen/workspace/test_coordination_project/coordination/docs/WINDOWS_GEMINI_WORKER.md)
