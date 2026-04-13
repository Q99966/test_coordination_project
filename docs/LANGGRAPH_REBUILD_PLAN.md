# LangGraph 重构项目计划

这份文档的目标是给下一个会话里的 Codex 一个清晰、可执行、可分阶段落地的项目构建计划。

当前仓库已经证明了几件事：

- 双 agent 协作是可行的
- proposal-only 前端流是有价值的
- PostgreSQL 作为审计和共享状态存储是可行的
- 手写 `supervisor.py + worker.py + message/document/task` 状态机会越来越重
- WSL / Windows 双端协作时，主管直接看本地代码文件会带来大量误判

下一版的核心目标不是在现有架构上继续修补，而是：

**从零构建一个 LangGraph 版协作系统，把“流程编排”与“代码执行”彻底分层。**

---

## 1. 项目目标

### 1.1 总目标

构建一个基于 LangGraph 的多 agent 协作系统，支持：

- 用户输入项目 brief
- 系统按项目类型拆解任务
- backend / frontend / agentic frontend 分工执行
- proposal-only 前端流
- 人工审核后 promote
- 整个流程可中断、可恢复、可追踪

### 1.2 这版必须解决的问题

相比当前版本，新系统必须优先解决这些结构性问题：

1. 不再用手写 supervisor 状态机驱动流程
2. 不再让 supervisor 依赖本地文件存在性来判断任务是否完成
3. 明确将“控制面”和“执行面”拆开
4. 让流程状态由 LangGraph 的 state graph 管理，而不是分散在多个脚本的 if/else 中
5. 让人工审核 proposal 成为正式的中断/恢复节点，而不是外部习惯
6. 保留审计能力，但减少无意义的消息和文档版本噪音

### 1.3 非目标

这版不要试图一次性解决所有问题。以下内容不属于第一阶段目标：

- 同一个数据库里托管多个项目租户
- 全自动生产级代码生成
- 浏览器端复杂实时语音能力
- 真正的跨机器分布式调度
- 完整权限系统和用户系统

---

## 2. 推荐总体架构

建议新项目采用四层结构。

### 2.1 控制面：LangGraph

LangGraph 负责：

- 流程状态
- 节点跳转
- 条件分支
- 中断/恢复
- 人工审核点
- 长流程持久化

LangGraph 不负责：

- 直接扫描代码目录判断任务是否完成
- 直接承担业务代码生成
- 直接做平台运维

### 2.2 执行面：Executors

保留“不同 agent 负责不同类型任务”的思路，但实现为独立执行器：

- `backend_executor`
- `frontend_structured_executor`
- `frontend_agentic_executor`
- 可选：`review_executor`

每个 executor 的职责只保留三件事：

1. 接受标准化输入
2. 执行具体工作
3. 返回标准化结果

不要让 executor 再承担图调度职责。

### 2.3 审计面：PostgreSQL

数据库继续保留，但角色要收窄。数据库应该主要保存：

- project brief
- graph run metadata
- task records
- document records
- artifact metadata
- review decisions
- execution logs / snapshots

数据库不再承担“流程引擎”的职责。

### 2.4 文件面：共享工作区

必须坚持一个原则：

**同一个项目实例只允许一个真实共享工作区。**

LangGraph 节点和各 executor 只交换：

- artifact path
- document id
- review status
- execution result

而不是跨平台互相扫描对方的工作区。

---

## 3. 推荐目录结构

下一个项目建议从一开始就按更清晰的分层来组织。

```text
langgraph_coordination/
  README.md
  requirements.txt
  pyproject.toml
  .env.example

  apps/
    cli.py
    run_local_graph.py
    review_proposals.py

  graph/
    __init__.py
    state.py
    nodes/
      intake.py
      backend_contract.py
      frontend_contract.py
      backend_impl.py
      frontend_structured_impl.py
      frontend_agentic_html.py
      frontend_agentic_css.py
      frontend_agentic_js.py
      review_gate.py
      promote.py
      finalize.py
    routers.py
    policies.py
    build_graph.py

  executors/
    __init__.py
    backend_executor.py
    frontend_structured_executor.py
    frontend_agentic_executor.py
    mock_executor.py

  integrations/
    __init__.py
    gemini_cli.py
    codex_local.py
    subprocess_utils.py

  storage/
    __init__.py
    db.py
    schema.sql
    repositories/
      projects.py
      runs.py
      tasks.py
      documents.py
      artifacts.py
      reviews.py

  domain/
    __init__.py
    briefs.py
    blueprints.py
    task_specs.py
    documents.py
    artifacts.py

  ops/
    run_wsl_stack.sh
    run_windows_worker.ps1
    bootstrap_db.py
    check_health.py

  generated/
  runtime/
  docs/
  tests/
```

---

## 4. 第一版必须保留的核心思想

虽然要重写，但下面这些思想是有价值的，建议保留。

### 4.1 proposal-only 前端流

这点必须保留，而且应该成为默认能力：

- agentic 前端任务先生成 proposal
- proposal 单独审查
- 再决定是否 promote

这比让 agent 直接改真实文件安全得多。

### 4.2 backend / structured frontend / agentic frontend 分工

这个分工是合理的，应保留：

- backend：后端 contract 与实现
- structured frontend：结构明确、边界清晰的前端任务
- agentic frontend：开放式 UI、多文件前端 proposal

### 4.3 brief 驱动 blueprint

当前已经验证过：

- 不同项目 brief 应该触发不同任务包

新系统必须从一开始就把 blueprint 作为正式的一层抽象，而不是事后补丁。

### 4.4 审计记录

要保留这些能力：

- 哪个节点做了什么
- 产出了哪些文档
- 产出了哪些 artifact path
- 哪些 proposal 经过了人工审核

但不应该再保留现在这种冗长、重复、难以维护的 message loop。

---

## 5. 第一阶段推荐支持的 blueprint

不要一上来做很多 blueprint。先做两类：

### 5.1 `coordination_protocol`

这是最保守的默认 blueprint，用来生成：

- backend contract
- frontend contract review
- backend stub
- frontend client SDK

它适合做最小流程验证。

### 5.2 `voice_assistant`

这是第一批真正带“应用感”的 blueprint，目标产物是：

- backend service
- client SDK
- frontend HTML proposal
- frontend CSS proposal
- frontend JS proposal

如果第一版能把这个 blueprint 跑通，就足够证明新架构成立。

后续再加：

- `notes_app`
- `todo_app`
- `dashboard`

---

## 6. LangGraph 状态模型设计

建议把 graph state 设计成显式结构，不要在节点之间传松散 dict。

### 6.1 最小 state 字段

至少应包含：

```python
{
  "project_name": str,
  "project_brief_id": str,
  "blueprint_name": str,
  "workspace_root": str,
  "run_id": str,

  "contract_backend_ready": bool,
  "contract_frontend_ready": bool,

  "backend_task_status": str | None,
  "frontend_structured_status": str | None,
  "frontend_agentic_status": dict,

  "documents": dict,
  "artifacts": list,
  "proposal_artifacts": list,
  "review_decisions": list,

  "errors": list,
  "warnings": list,
}
```

### 6.2 状态设计原则

- state 必须显式、稳定、可序列化
- 不要在 state 里塞不可重放对象
- 不要把 subprocess 句柄、数据库连接等运行时对象放进去
- 所有副作用结果都要用结构化数据表示

---

## 7. 推荐图节点设计

建议初版 graph 至少包含以下节点。

### 7.1 `intake_project_brief`

职责：

- 读取用户输入的 brief
- 推断 blueprint
- 初始化 state
- 写入项目 brief 文档

输出：

- `project_brief_id`
- `blueprint_name`

### 7.2 `draft_backend_contract`

职责：

- 调用 backend executor
- 生成 backend contract 文档
- 更新 state 的 backend contract readiness

### 7.3 `review_frontend_contract`

职责：

- 调用 frontend structured executor
- 对 backend contract 进行前端视角 review
- 标记 frontend contract readiness

### 7.4 `implement_backend_service`

职责：

- 调用 backend executor
- 生成 backend service / API 实现
- 写 implementation document
- 上报 artifact metadata

### 7.5 `implement_frontend_structured`

职责：

- 调用 structured frontend executor
- 生成 client SDK / typed API layer
- 写 implementation document

### 7.6 `propose_frontend_html`

职责：

- 调用 agentic frontend executor
- 生成 HTML proposal artifact

### 7.7 `propose_frontend_css`

职责：

- 调用 agentic frontend executor
- 生成 CSS proposal artifact

### 7.8 `propose_frontend_js`

职责：

- 调用 agentic frontend executor
- 生成 JS proposal artifact

### 7.9 `review_proposals_gate`

职责：

- 检查 proposal 是否齐全
- 进入人工审核中断
- 等待用户给出 approve / reject / revise

这一节点必须使用 LangGraph 的 interrupt / resume 模式。

### 7.10 `promote_approved_proposals`

职责：

- 将已批准 proposal promote 到真实工作区
- 记录 promote 结果

### 7.11 `finalize_project_run`

职责：

- 汇总所有文档
- 生成最终 summary
- 记录运行结果

---

## 8. 节点之间的路由建议

不要把所有逻辑塞进一个超级节点。建议显式分支。

### 8.1 主路线

```text
brief
-> backend contract
-> frontend contract review
-> backend implementation
-> frontend structured implementation
-> frontend agentic html/css/js
-> review gate
-> promote
-> finalize
```

### 8.2 失败路线

任一 executor 返回：

- `blocked`
- `needs_clarification`
- `failed`

应进入单独失败处理节点，而不是继续向前推进。

### 8.3 可重试路线

对于：

- CLI 超时
- 响应格式错误
- proposal 不满足目标路径

可以做有限次数重试。

建议：

- 单节点最大重试次数：2
- 超过后进入人工干预分支

---

## 9. Executor 接口设计

所有 executor 都应遵守统一输入输出协议。

### 9.1 输入

```python
{
  "project_name": "...",
  "workspace_root": "...",
  "task_title": "...",
  "task_description": "...",
  "blueprint_name": "...",
  "related_documents": [...],
  "target_artifact_path": "...",
}
```

### 9.2 输出

```python
{
  "status": "done" | "blocked" | "failed",
  "summary": "...",
  "documents": [
    {"document_id": "...", "title": "...", "content": "..."}
  ],
  "artifacts": [
    {"path": "...", "kind": "...", "origin": "..."}
  ],
  "proposal_artifacts": [
    {"path": "...", "kind": "..."}
  ],
  "warnings": [...],
  "errors": [...],
}
```

### 9.3 要求

- 所有节点都只认这个结构化结果
- 不要再靠外部 message 表去猜结果
- 不要依赖“某文件若存在则代表完成”

---

## 10. proposal 审核机制设计

这是新系统的重点之一。

### 10.1 为什么必须做成正式机制

proposal-only 是当前系统里最有价值的安全能力之一。  
它不应该只是一个脚本习惯，而应该成为正式工作流：

- 生成 proposal
- 挂起等待审核
- 审核通过后 promote
- 审核失败则返工

### 10.2 审核对象

至少支持：

- HTML proposal
- CSS proposal
- JS proposal

后续可扩展到：

- backend migration proposal
- schema proposal
- refactor proposal

### 10.3 审核记录

数据库里建议单独建 `reviews` 或 `proposal_reviews` 表，记录：

- run id
- project name
- artifact path
- review status
- reviewer
- decision note
- reviewed at

---

## 11. 数据库存储建议

新版本数据库要更轻、更清晰。

### 11.1 建议保留的表

- `projects`
- `runs`
- `documents`
- `artifacts`
- `reviews`
- 可选：`node_executions`

### 11.2 不建议继续沿用的重逻辑表

如果不是为兼容旧系统，建议不要继续把核心逻辑建立在：

- `agent_messages`
- `tasks` 轮询
- supervisor 消费 pending message

LangGraph 本身就能承担大部分流程状态职责。

### 11.3 文档设计原则

- 文档只保存业务上有意义的内容
- summary 不要每轮都重写
- integration package 只在内容变化时更新

---

## 12. 工作区与跨平台策略

这是新项目必须一开始就写死的工程约束。

### 12.1 必须有一个共享工作区

同一个项目实例只允许一个真实共享工作区。

推荐两种方式二选一：

1. 项目放在 WSL 路径内，Windows 通过 `\\\\wsl$\\...` 访问
2. 项目放在 Windows 盘，WSL 通过 `/mnt/d/...` 访问

### 12.2 不允许的方式

不要这样做：

- WSL 一份 repo
- Windows 再复制一份 repo
- 让两个 agent 分别在两份目录里工作

这会必然导致“产物存在性”和“当前代码状态”失真。

### 12.3 supervisor 规则

LangGraph 控制面不直接依赖本地代码目录来推进流程。  
工作区的存在主要服务于 executor 和最终人工验证。

---

## 13. 迁移旧项目时可复用的东西

旧仓库不是全废，可以挑选复用。

### 13.1 可以复用

- brief -> blueprint 的思路
- proposal promote 思路
- recovery / health check 的运维经验
- notes app / voice assistant 这些样例任务内容
- backend / frontend 产物模板的部分代码

### 13.2 不建议继续背过去的东西

- 手写 `supervisor.py` 里的 seed / reroute / pending update 状态机
- message 驱动的轮询式 orchestration
- supervisor 基于本地文件扫描判断完成
- 跨平台文件存在性作为流程控制条件

---

## 14. 阶段拆分建议

建议按 5 个里程碑做，不要一口气全上。

### 阶段 1：最小 LangGraph 骨架

目标：

- 可以 intake brief
- 可以跑 backend contract
- 可以跑 frontend contract review
- 可以 finalize summary

验收标准：

- 一个最小测试库里 graph 能完整跑完
- state 持久化可恢复

### 阶段 2：接入 backend implementation 与 structured frontend

目标：

- backend executor 生成 service
- structured executor 生成 client SDK

验收标准：

- 产物真实落盘
- 文档真实入库

### 阶段 3：接入 agentic proposal 流

目标：

- HTML/CSS/JS proposal 节点接入图
- proposal artifact path 可追踪

验收标准：

- proposal 三件套都能生成

### 阶段 4：人工审核与 promote

目标：

- review gate interrupt/resume
- 审核结果落库
- promote 节点完成真实写入

验收标准：

- 一次完整“proposal -> 审核 -> promote”成功

### 阶段 5：运维与可视化

目标：

- health check
- run status 查看
- 基本日志与错误面板

验收标准：

- 能快速判断某个 graph run 卡在哪个节点

---

## 15. 测试计划

这版必须把测试作为正式工作的一部分，而不是最后补。

### 15.1 单元测试

至少覆盖：

- blueprint 推断
- state 转换
- route 条件
- document upsert 去重
- proposal path 规则

### 15.2 节点级测试

每个 executor 节点都要有 mock 测试：

- 成功
- blocked
- malformed response
- retry 后成功

### 15.3 端到端 smoke test

至少保留这 2 条：

1. `coordination_protocol` smoke
2. `voice_assistant` smoke

每条 smoke test 都应该：

- 创建新数据库
- 初始化 schema
- 跑完整图
- 检查最终 artifacts / documents / review state

### 15.4 失败恢复测试

必须做：

- 节点执行到一半中断
- graph 恢复
- 不重复产生副作用

这是 LangGraph 版本的核心价值之一。

---

## 16. 推荐技术决策

### 16.1 推荐使用 Python 版 LangGraph

原因：

- 现有仓库主要是 Python
- 便于复用现有 artifact builder 和数据库逻辑
- 便于在 WSL 环境里统一运行

### 16.2 保持 executor 为普通 Python 模块

不要一开始就做成微服务。  
先做本地可调用执行器，后面真需要再外置。

### 16.3 数据库 schema 用显式 SQL 管理

建议新项目一开始就带：

- `storage/schema.sql`
- `ops/bootstrap_db.py`

不要再只靠文档手工建表。

### 16.4 日志要结构化

建议至少保证：

- 每个节点开始 / 结束
- 每个 executor 输入摘要
- 每个 executor 输出摘要
- 每个 interrupt / resume 事件

---

## 17. 给下个会话 Codex 的明确指令

下面这段可以直接复制给下个会话。

### 17.1 建议直接复制的 brief

```text
请从零构建一个 LangGraph 版多 agent 协作系统，不要在当前手写 supervisor/message loop 架构上继续打补丁。

目标：
1. 用 LangGraph 作为唯一流程编排层
2. 把 backend / structured frontend / agentic frontend 做成独立 executor
3. PostgreSQL 只负责审计和状态落库，不再充当流程引擎
4. 保留 proposal-only 前端流，并把 proposal review 做成正式 interrupt/resume 节点
5. 第一版只支持两个 blueprint：
   - coordination_protocol
   - voice_assistant
6. 第一版必须跑通一个 voice assistant 端到端 smoke test，生成：
   - backend service
   - client SDK
   - frontend HTML/CSS/JS proposals
7. 同一个项目实例只允许一个共享工作区，主管节点不得依赖本地代码文件存在性来推进流程

请先做：
1. 项目目录结构设计
2. graph state 设计
3. 节点划分
4. 数据库 schema
5. 最小可运行 graph
6. smoke test

要求：
- 写清楚注释
- 每一步都做测试
- 不要把所有逻辑堆进一个文件
- 优先保证架构边界清晰，再逐步补功能
```

### 17.2 对下个会话的技术要求

下个会话里 Codex 应该优先产出：

1. 新仓库骨架
2. LangGraph graph builder
3. 统一 state schema
4. `voice_assistant` blueprint
5. 可执行 smoke test

只有这些完成之后，再去考虑：

- UI
- ops 脚本
- proposal 审核面板

---

## 18. 最终判断

这次重建的方向应该是：

**用 LangGraph 替换控制面，而不是把旧系统完整照搬一遍。**

如果下个会话还在做这些事情，就说明方向偏了：

- 继续扩展旧 `supervisor.py`
- 继续加新的 message 状态
- 继续让 supervisor 通过文件存在性判断任务完成
- 继续把 WSL / Windows 的工作区差异当作“编排问题”来修

正确方向应该始终围绕：

- graph
- state
- executor
- review gate
- audit

这几个核心对象推进。
