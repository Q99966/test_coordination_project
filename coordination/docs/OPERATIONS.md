# Coordination 运维文档

本文档面向“把这个项目长期跑起来”的场景，重点覆盖：

- 常驻运行建议
- WSL / Windows 的职责划分
- 日志与运行痕迹查看方式
- 断网、中断、卡死的恢复方法
- 常见故障排查

如果你只是想先用起来，请先读 [USAGE_GUIDE.md](/home/chen/workspace/test_coordination_project/coordination/docs/USAGE_GUIDE.md)。

## 1. 运维目标

当前系统的理想运维形态不是“一次性手工点命令”，而是：

- supervisor 常驻
- backend worker 常驻
- Windows structured worker 常驻
- Windows agentic worker 常驻
- interrupted task recovery 定时巡检
- agentic proposal 保持人工 promote

这意味着系统可以自动完成：

- 任务消费
- update 写回
- reroute
- summary 刷新
- 中断恢复

同时保留：

- proposal 审批闸门
- 高风险文件修改的人类确认

## 2. 推荐常驻拓扑

### 2.1 WSL 侧

建议常驻：

- `python supervisor.py`
- `python worker.py codex-backend`

职责：

- 处理数据库协议面
- 处理 backend task
- 维护共享文档
- 维护 `project-sync-summary`

### 2.2 Windows 侧

建议常驻：

- `.\start_gemini_worker.ps1 -PollSeconds 15`
- `.\start_gemini_agentic_worker.ps1 -PollSeconds 15`

职责：

- 处理 structured frontend task
- 处理 agentic proposal task
- 调用 Gemini CLI

## 3. 推荐运行参数

### 3.1 structured worker

```powershell
.\start_gemini_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 15
```

### 3.2 agentic worker

默认安全模式：

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 15
```

显式放开直接编辑时才用：

```powershell
.\start_gemini_agentic_worker.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -PollSeconds 15 `
  -AllowDirectToolEdits
```

### 3.3 恢复脚本

推荐定时巡检：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30
```

### 3.4 健康检查脚本

推荐在日常巡检或常驻运行后使用：

```bash
python check_stack_health.py --project-name voice-assistant
```

默认模式适合手工运行或混合运行场景，不会因为你没有启用常驻 stack 就直接报硬失败。

只检查当前平台上的 pid：

```bash
python check_stack_health.py --project-name voice-assistant --scope auto
```

显式按 WSL 侧检查：

```bash
python check_stack_health.py --project-name voice-assistant --scope wsl
```

显式按 Windows 侧检查：

```bash
python check_stack_health.py --project-name voice-assistant --scope windows
```

如果你已经启用了 [run_wsl_stack.sh](/home/chen/workspace/test_coordination_project/coordination/run_wsl_stack.sh) 或 [run_windows_stack.ps1](/home/chen/workspace/test_coordination_project/coordination/run_windows_stack.ps1)，并且希望“进程不在就直接失败”，再加：

```bash
python check_stack_health.py --project-name voice-assistant --require-processes
```

它会统一检查：

- `runtime/ops/` pid 文件
- `project-sync-summary`
- pending supervisor updates
- 超过阈值的 `doing` 任务
- `generated/agentic/proposals/` 下待审 proposal

## 4. 一键启动与停止

### 4.1 WSL stack

启动：

```bash
chmod +x run_wsl_stack.sh stop_wsl_stack.sh
./run_wsl_stack.sh
```

启动后立即做本平台健康检查：

```bash
RUN_HEALTH_CHECK=1 ./run_wsl_stack.sh
```

停止：

```bash
./stop_wsl_stack.sh
```

默认行为：

- 启动 supervisor 循环
- 启动 backend worker 循环
- 日志写到 `runtime/ops/`
- pid 文件写到 `runtime/ops/`

可选环境变量：

```bash
PROJECT_NAME=voice-assistant
SUPERVISOR_INTERVAL=10
BACKEND_INTERVAL=10
PYTHON_BIN=python
```

例如：

```bash
PROJECT_NAME=voice-assistant SUPERVISOR_INTERVAL=15 BACKEND_INTERVAL=15 ./run_wsl_stack.sh
```

也可以指定健康检查等待时间：

```bash
RUN_HEALTH_CHECK=1 HEALTH_CHECK_DELAY=5 ./run_wsl_stack.sh
```

### 4.2 Windows stack

启动：

```powershell
.\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination
```

启动后立即做本平台健康检查：

```powershell
.\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -RunHealthCheck
```

停止：

```powershell
.\stop_windows_stack.ps1
```

默认行为：

- 启动 structured worker
- 启动 agentic worker
- pid 文件写到 `runtime\ops\`

如需放开 agentic direct edits：

```powershell
.\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -AllowDirectToolEdits
```

如需调大启动后的健康检查等待时间：

```powershell
.\run_windows_stack.ps1 `
  -ProjectName voice-assistant `
  -Workspace D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination `
  -RunHealthCheck `
  -HealthCheckDelaySeconds 5
```

## 5. WSL 侧定时恢复

推荐每 10 分钟巡检一次。

先手工 dry-run：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 --dry-run
```

然后配置 `cron`：

```bash
crontab -e
```

加入：

```cron
*/10 * * * * cd /home/chen/workspace/test_coordination_project/coordination && /usr/bin/python3 recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 >> /tmp/coordination_recover.log 2>&1
```

查看：

```bash
crontab -l
tail -f /tmp/coordination_recover.log
```

## 6. Windows 定时恢复

如果你希望 Windows 也做巡检，可以用任务计划程序。

先确认命令可跑：

```powershell
python .\recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 --dry-run
```

然后创建任务：

```powershell
schtasks /Create /SC MINUTE /MO 10 /TN "CoordinationRecover" /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -Command \"cd 'D:\chenzhihan\Code\PythonCode\test_coordination_project\coordination'; python .\recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 *> recovery.log\"" /F
```

手动触发一次：

```powershell
schtasks /Run /TN "CoordinationRecover"
```

查看：

```powershell
schtasks /Query /TN "CoordinationRecover" /V /FO LIST
Get-Content .\recovery.log
```

## 7. proposal-only 运维建议

如果系统长期运行，建议保持以下默认策略：

- agentic worker 默认 `proposal-only`
- proposal 落到 `generated/agentic/proposals/...`
- 人工确认后再 promote

这样做的好处：

- 降低误改真实文件风险
- 出问题时更容易审计
- proposal 可以复查、回滚、对比

## 8. 运行痕迹查看

### 7.1 structured worker

```powershell
Get-ChildItem .\runtime\gemini_worker -Recurse
Get-Content .\runtime\gemini_worker\task-000021\stdout.txt
Get-Content .\runtime\gemini_worker\task-000021\stderr.txt
```

### 7.2 agentic worker

```powershell
Get-ChildItem .\runtime\gemini_agentic_worker -Recurse
Get-Content .\runtime\gemini_agentic_worker\task-000030\stdout.txt
Get-Content .\runtime\gemini_agentic_worker\task-000030\stderr.txt
```

### 8.3 summary

WSL:

```bash
python supervisor.py
```

重点看 `project-sync-summary` 中：

- `## Frontend Execution Lanes`
- `## Agentic Proposals`
- `## Incoming Updates`

## 9. 健康检查

最推荐的日常自检命令：

```bash
python check_stack_health.py --project-name voice-assistant
```

如果系统已经跑成长驻模式，这条命令会告诉你：

- 本平台对应的 pid 是否还活着
- 另一侧平台的 pid 文件是否存在
- `project-sync-summary` 是否新鲜
- 是否还有 pending supervisor updates
- 是否存在超时 `doing` 任务
- 是否还有待人工 promote 的 proposal

如果你只想看超时阈值为 30 分钟以外的卡死任务：

```bash
python check_stack_health.py --project-name voice-assistant --stale-minutes 30
```

## 10. 常见异常与处理

### 10.1 任务卡在 `doing`

最常见原因：

- 断网
- Gemini CLI 中断
- worker 进程异常退出

处理方式：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 --dry-run
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30
```

### 10.2 agentic proposal 没有生成

先看 runtime：

```powershell
Get-Content .\runtime\gemini_agentic_worker\task-<id>\stdout.txt
Get-Content .\runtime\gemini_agentic_worker\task-<id>\stderr.txt
```

再看 task update：

```bash
python supervisor.py
```

最后看 proposal 目录：

```bash
find generated/agentic/proposals -type f
```

### 10.3 worker 没有消费到任务

先确认任务状态和路由：

```bash
python - <<'PY'
from db import fetch_all_tasks
from task_routing import detect_route
for row in fetch_all_tasks(limit=200, project_name='voice-assistant'):
    if row['status'] in {'todo', 'doing', 'blocked', 'review'}:
        print(row['task_id'], row['status'], row.get('assignee_agent'), detect_route(row), row['title'])
PY
```

再看：

- assignee 是否对
- status 是否是 worker 可消费状态
- route 是否和当前 lane 匹配

### 10.4 `api-contract` 被污染

当前系统已经对 agentic lane 做了保护。  
如果你怀疑 contract 被污染，先运行：

```bash
python supervisor.py
```

然后检查：

```bash
python - <<'PY'
from db import get_document
import pprint
pprint.pp(get_document('api-contract'))
PY
```

## 11. 巡检清单

日常巡检建议只看这些：

1. `project-sync-summary` 是否更新
2. 是否存在 오래 `doing` 的任务
3. `generated/agentic/proposals/` 是否有待审 proposal
4. `runtime/` 是否出现持续的 CLI 参数错误或解码错误
5. `api-contract` 是否仍是合法结构

## 12. 推荐运维节奏

### 12.1 日常运行

- 常驻 worker
- 每 10 分钟恢复巡检
- 定期运行健康检查
- proposal 人工审核

### 12.2 长任务运行

默认使用：

- structured worker 正常跑
- agentic worker 用 proposal-only

不要默认让长任务直接落到真实 repo 文件。

### 12.3 出故障时

建议按这个顺序：

1. 先跑 `python check_stack_health.py --project-name voice-assistant`
2. 看任务状态
3. 看 runtime stdout/stderr
4. 跑恢复脚本
5. 再重启对应 worker
6. 最后跑 `supervisor.py` 收敛状态

## 13. 推荐文档入口

- 使用手册： [USAGE_GUIDE.md](/home/chen/workspace/test_coordination_project/coordination/docs/USAGE_GUIDE.md)
- 架构文档： [ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md)
- 演示流程： [DEMO_RUNBOOK.md](/home/chen/workspace/test_coordination_project/coordination/docs/DEMO_RUNBOOK.md)
