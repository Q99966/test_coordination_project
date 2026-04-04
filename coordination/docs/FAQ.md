# Coordination FAQ / Troubleshooting

这份文档收录的是当前项目最常见、最容易反复踩到的问题。

如果你想看系统设计，请读 [ARCHITECTURE.md](/home/chen/workspace/test_coordination_project/coordination/docs/ARCHITECTURE.md)。  
如果你想看常驻运行和恢复策略，请读 [OPERATIONS.md](/home/chen/workspace/test_coordination_project/coordination/docs/OPERATIONS.md)。

## 1. 为什么 Windows 看不到 WSL 生成的文件，或者 WSL 看不到 Windows 生成的文件？

最常见原因是：

- WSL 和 Windows 指向的不是同一个物理仓库目录

例如：

- Windows 在 `D:\...`
- WSL 在 `/home/chen/...`

但两边其实不是同一份工作树。

正确做法：

- 让 WSL 和 Windows 都指向同一个仓库目录
- 最好是同一个物理项目根目录

判断方法：

Windows:

```powershell
Get-Item .\generated\agentic\proposals\frontend\index.html
```

WSL:

```bash
ls -l generated/agentic/proposals/frontend/index.html
```

如果两边都能看到同一个文件，说明共享目录已经统一。

## 2. 为什么任务会卡在 `doing`？

最常见原因：

- 断网
- Gemini CLI 中断
- worker 进程被杀掉
- CLI 输出异常导致 worker 没走完后处理

恢复方式：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 --dry-run
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30
```

如果你知道具体 task id，也可以直接恢复：

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --task-id task-000026
```

## 3. 为什么 structured worker 会把 frontend task 标成 `blocked`？

这通常不是 bug，而是路由保护在生效。

当前 structured frontend worker 的职责是：

- contract review
- 结构化前端任务
- 稳定的 implementation/handoff 类型任务

如果它收到的是：

- open-ended
- 多文件探索
- 明显应该走 agentic 的任务

它会故意返回 `blocked`，而不是假装完成。

后续流程应该是：

```text
structured worker blocked
-> supervisor 读取 update
-> 创建 agentic follow-up
-> agentic worker 接手
```

## 4. 为什么 agentic worker 显示 `Pending agentic tasks: 0`，但我明明有任务？

常见原因有三类：

1. supervisor 还没把 source task 的 blocker 消化成 follow-up
2. 这些任务虽然是 `frontend_agentic`，但状态不是 `todo/review`
3. 你看到的是 source task，不是可执行的 follow-up

先检查数据库里的任务状态和 route：

```bash
python - <<'PY'
from db import fetch_all_tasks
from task_routing import detect_route
for row in fetch_all_tasks(limit=200, project_name='voice-assistant'):
    if row['status'] in {'todo', 'doing', 'blocked', 'review'}:
        print(row['task_id'], row['status'], row.get('assignee_agent'), detect_route(row), row['title'])
PY
```

如果是刚跑完 structured worker，通常要先再跑一次：

```bash
python supervisor.py
```

## 5. 为什么 agentic task 虽然 `done` 了，但没有生成我想要的文件？

最常见原因是 prompt 约束不够强，模型把多个任务都收敛成了同一个文件，比如：

- CSS task 也输出成 `frontend/index.html`
- JS task 也输出成 `frontend/index.html`

解决办法：

- 把任务标题和描述写得更窄
- 明确要求：
  - `Return code_artifact.code_path exactly "frontend/styles/app.css"`
  - `Return CSS only`

现在 `fullstack test v2` 已经采用了这种更强约束写法。

## 6. 为什么 proposal 会出现在 `generated/agentic/proposals/...`，而不是直接改真实文件？

因为当前 agentic worker 默认是 proposal-only 模式。

这是刻意设计的安全边界：

- 允许探索
- 允许生成方案
- 不默认覆盖真实文件

要落地真实文件，应该走：

```text
proposal -> review -> promote
```

用的脚本是：

- [promote_agentic_proposal.py](/home/chen/workspace/test_coordination_project/coordination/promote_agentic_proposal.py)

## 7. 什么时候应该用 `-AllowDirectToolEdits`？

只在以下场景建议使用：

- 你明确要让 Gemini 直接改工作区文件
- 任务边界已经比较清楚
- 你接受更高风险

默认不建议长期开着。  
对于大多数场景，proposal-only 更稳。

## 8. 为什么 `check_simple_fullstack_test.py` 之前会失败，但我看起来已经跑通了？

因为旧版 checker 假设：

- 必须存在 follow-up task
- proposal 文件必须在当前这份本地工作树里可见

但真实运行里可能出现：

- agentic source task 直接完成
- proposal 文件写在另一侧工作区
- 路径只存在于 `task_update` 中

现在 checker 已经修正为：

- 接受 direct source task completion
- 接受通过 `task_update` 记录的 proposal 路径

## 9. 为什么 backend implementation 被 `api-contract` gate 挡住？

这是当前 structured backend worker 的正常行为。

只要 `api-contract` 里：

- backend section 未完成
- frontend section 未完成

backend implementation 就会返回 `blocked`。

这意味着你应该先走：

1. backend contract
2. frontend contract review
3. backend implementation

而不是直接从 implementation 开始。

## 10. proposal-only 和 direct edits 应该怎么选？

推荐默认选择：

- `proposal-only`

适合：

- 长任务
- 多文件任务
- 不想一直盯着批准
- 希望先审方案再落地

选择 `direct edits` 的场景：

- 你明确知道目标文件
- 任务边界窄
- 希望减少 promote 这一步

## 11. 为什么 `backend_api.py` 看起来不是当前任务生成的？

因为 `generated/backend_api.py` 可能是旧 task 留下来的历史产物。

判断方法：

看文件头里的：

- `SOURCE_TASK_ID`
- `API_CONTRACT_VERSION`

如果它指向的是旧 task，比如 `task-000012`，那说明它不是当前测试轮次生成的。

现在 notes app v2 的后端产物目标已经改成：

- `generated/notes_backend.py`

## 12. 中断后没有 `stdout.txt` / `stderr.txt`，是不是更严重？

通常不是。

这一般说明中断发生在：

1. task 已被标成 `doing`
2. 但 worker 还没写 runtime 文件

这种情况往往比“写了一半坏文件”更简单，因为副作用更少。  
处理方式还是：

- 恢复 task 状态
- 重跑 worker

## 13. 我想长时间运行，但不想一直守着电脑批准，应该怎么配？

推荐组合：

- structured worker 正常轮询
- agentic worker 默认 proposal-only
- `recover_interrupted_tasks.py` 定时跑
- proposal 统一人工 promote

也就是：

```text
自动执行 + 自动恢复 + 人工采纳 proposal
```

这是当前最实用的长期运行方案。

## 14. 如何快速确认系统现在是健康状态？

最小检查集：

1. 刷一次 summary

```bash
python supervisor.py
```

2. 看大测试检查器

```bash
python check_simple_fullstack_test.py
```

3. 看有没有卡死任务

```bash
python recover_interrupted_tasks.py --project-name voice-assistant --stale-minutes 30 --dry-run
```

如果这三步都正常，系统通常就在一个可继续工作的状态。
