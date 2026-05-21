---
step: step-1
title: 项目初始化与数据层定义
last_updated: 2026-04-23
status: done
source_overview: ./OVERVIEW.md
---

# step-1 — 项目初始化与数据层定义

## 1. Anchored Step Entry

- **Objective:** 搭建项目骨架，定义统一数据库 Schema（RawArchiveItem、Conversation、MessageRecord），使后续所有 step 在同一数据契约上开发。
- **Input dependencies:** 无。
- **Deliverables:** 可运行的后端项目（FastAPI + PostgreSQL），数据库迁移脚本，三张核心表已创建。
- **Step DoD:**
  1. 项目目录结构就位（FastAPI、Alembic 或等效迁移工具、PostgreSQL 连接配置）。
  2. `RawArchiveItem`、`Conversation`、`MessageRecord` 三张表按标准化 Schema 创建，字段与约束符合 `../../../overview.md` 标准化 Schema 章节定义。
  3. 本地开发环境可运行后端服务，数据库连接正常，健康检查端点可达。
- **Scope ceiling:** 不实现业务逻辑，不实现任何 API 路由，不启动前端，不引入 pgvector 扩展。

本文件仅将 `./OVERVIEW.md` 中的 step-1 展开为实现级执行计划，不重定义 step 边界、DoD 或版本范围。

## 2. Current State

当前仓库仅有规划文档，尚未存在后端项目骨架、数据库配置、迁移工具或可运行服务。step-1 的职责是建立后续开发所依赖的最小后端基线，并把标准化数据契约落为数据库表结构。

## 3. Scope and Non-Goals

### In Scope

- 建立独立后端目录与依赖声明，服务基于 FastAPI。
- 建立 PostgreSQL 连接配置、会话管理与迁移工具。
- 落地 `RawArchiveItem`、`Conversation`、`MessageRecord` 三张核心表。
- 提供一个只用于进程与数据库连通性确认的健康检查端点。
- 提供本地开发启动方式，使数据库迁移与服务启动均可执行。

### Deferred

- Gemini Web 解析器、原始归档写入、标准化导入链路，延后至 `./OVERVIEW.md` 的 step-2。
- Conversation 列表、详情、关键词检索接口，延后至 step-3。
- Console 界面集成契约与任何页面实现，延后至 step-4；PCE 仓库不维护独立前端。
- Topic 标注逻辑与 Topic 页面，延后至 step-5；本 step 仅预留 `MessageRecord.topic_ids` 字段。
- 关键词检索的专用索引策略，延后至 step-3，待真实查询路径确定后补充。

### Not Doing

- `pgvector` 扩展、向量检索及任何语义检索能力，不在 `v0.1` 范围内；如后续版本仍保留该方向，再由 `v0.2+` 规划重新纳入。
- 任何 direct chat、summary、timeline、insight、GraphRAG 相关结构，不在本 step 内落库。

## 4. Design Decisions

### 4.1 Project Layout

后端放置于仓库根目录下的 `backend/`。该布局与 `v0.1` 的后续 step 相容：step-3 继续扩展后端 API，step-4 明确 Console 集成契约，不要求在 PCE 仓库引入前端脚手架。

### 4.2 Dependency and Runtime Baseline

后端依赖以 `backend/pyproject.toml` 管理，最小依赖集为：

- `fastapi`
- `uvicorn`
- `sqlalchemy`
- `alembic`
- `psycopg`
- `pydantic-settings`
- `pytest` 与 `httpx` 作为最小测试依赖

数据库固定为 PostgreSQL。step-1 默认提供一个本地 PostgreSQL 启动方案，优先使用仓库根目录的 `compose.yml`；若开发者已有本地 PostgreSQL，可直接通过环境变量覆盖连接串。

### 4.3 ORM and Session Strategy

step-1 采用 SQLAlchemy 2.x 的同步会话，而不在当前阶段引入异步 ORM。理由如下：

- 本 step 仅覆盖迁移、Schema 建立与健康检查，同步会话足以满足需求。
- 同步会话降低初始化复杂度，避免在基础设施尚未稳定前引入异步数据库管理样板代码。
- 该选择不阻塞 step-3 的 REST 读取接口实现；如后续确有必要，再在后续 step 内显式评估是否迁移为异步。

### 4.4 Database Shape and Constraints

三张表严格对应 `../../../overview.md` 标准化 Schema 章节的最小 Schema，并在数据库层补充足以支撑后续 step 的约束。

```sql
raw_archive_items (
  id TEXT PRIMARY KEY,
  platform TEXT NOT NULL CHECK (platform IN ('chatgpt', 'claude', 'gemini_web', 'cli', 'manual')),
  source_type TEXT NOT NULL,
  imported_at TIMESTAMPTZ NOT NULL,
  checksum TEXT NOT NULL UNIQUE,
  payload JSONB NOT NULL,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb
)

conversations (
  id TEXT PRIMARY KEY,
  platform TEXT NOT NULL CHECK (platform IN ('chatgpt', 'claude', 'gemini_web', 'cli', 'manual')),
  source_conversation_id TEXT NOT NULL,
  title TEXT NULL,
  started_at TIMESTAMPTZ NULL,
  updated_at TIMESTAMPTZ NULL,
  raw_archive_id TEXT NOT NULL REFERENCES raw_archive_items(id) ON DELETE RESTRICT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (platform, source_conversation_id)
)

message_records (
  id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  source_message_id TEXT NULL,
  timestamp TIMESTAMPTZ NULL,
  role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
  content TEXT NOT NULL,
  topic_ids TEXT[] NOT NULL DEFAULT '{}',
  importance DOUBLE PRECISION NULL CHECK (importance IS NULL OR (importance >= 0 AND importance <= 1)),
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb
)
```

除表定义外，本 step 同步建立以下约束与索引：

- `message_records` 上的部分唯一索引：`UNIQUE (conversation_id, source_message_id) WHERE source_message_id IS NOT NULL`，为 step-2 的幂等导入提供直接支撑。
- `conversations(raw_archive_id)`、`message_records(conversation_id)`、`message_records(timestamp)` 的普通索引，覆盖后续常见关联与排序路径。

ID 字段在数据库中统一存储为 `TEXT`，由应用层生成 UUID 字符串。该选择保持与上游 Schema 的 `string` 定义一致，并避免在 step-1 引入额外 PostgreSQL 扩展或数据库端 ID 生成策略。

### 4.5 Health Check Contract

step-1 仅新增一个基础健康检查端点，不视为业务 API。端点固定为 `GET /healthz`，返回体如下：

```json
{
  "status": "ok",
  "database": "ok"
}
```

当应用进程可启动但数据库不可达时，端点返回 `503 Service Unavailable`，返回体如下：

```json
{
  "status": "degraded",
  "database": "unreachable"
}
```

该端点只执行轻量数据库探测，不访问业务表，不暴露异常堆栈或连接细节。

## 5. File and Module Impact

step-1 预期新增或初始化以下文件：

```text
backend/
  pyproject.toml
  app/
    main.py
    api/
      health.py
    core/
      config.py
    db/
      base.py
      session.py
    models/
      __init__.py
      raw_archive_item.py
      conversation.py
      message_record.py
  alembic.ini
  alembic/
    env.py
    script.py.mako
    versions/
      <revision>_create_core_tables.py
  tests/
    test_health.py
compose.yml
.env.example
```

文件职责如下：

- `backend/app/main.py` 负责 FastAPI 应用创建与路由注册。
- `backend/app/api/health.py` 仅承载健康检查逻辑。
- `backend/app/core/config.py` 定义环境变量读取与配置对象。
- `backend/app/db/base.py` 集中导出 ORM `Base` 与 metadata。
- `backend/app/db/session.py` 定义数据库 engine 与会话工厂。
- `backend/app/models/*.py` 分别定义三张核心表的 ORM 模型。
- `backend/alembic/versions/*.py` 负责首个初始化迁移。
- `backend/tests/test_health.py` 提供最小 HTTP 冒烟测试。
- `compose.yml` 提供本地 PostgreSQL 容器。
- `.env.example` 记录最小必需环境变量，如 `DATABASE_URL`。

## 6. Implementation Plan

### Phase 1 — Scaffold Backend Baseline

- 创建 `backend/` 目录、依赖声明与应用入口。
- 建立配置读取逻辑，要求本地运行仅依赖 `DATABASE_URL` 即可启动。
- 准备 PostgreSQL 的本地默认启动方式与示例环境变量文件。

### Phase 2 — Define ORM Models and Migration Wiring

- 创建统一 ORM `Base`、数据库会话工厂与模型注册入口。
- 分别实现 `RawArchiveItem`、`Conversation`、`MessageRecord` 模型。
- 初始化 Alembic，并确保模型 metadata 可被自动发现。

### Phase 3 — Create Initial Migration

- 生成或手写第一版迁移，明确创建三张表、外键、唯一约束与基础索引。
- 保证迁移可从空数据库直接执行至 `head`，不依赖额外数据库扩展。
- 确保回滚路径存在，至少支持 `alembic downgrade -1` 删除本 step 建立的对象。

### Phase 4 — Wire Health Check and Startup Path

- 注册 `GET /healthz` 路由。
- 在健康检查中执行一次轻量 SQL 探测，例如 `SELECT 1`。
- 保证数据库可达时服务返回 `200`，数据库不可达时返回 `503`，且不暴露内部异常信息。

## 7. Constraints and Invariants

- `RawArchiveItem.payload` 在后续所有 step 中均视为只读原始归档，本 step 只负责为该字段建立不可替代的存储位点，不在数据库层添加自动变换逻辑。
- `Conversation` 与 `MessageRecord` 只承载标准化后的基础字段，不提前加入 summary、embedding、entity、topic explanation 等扩展列。
- 所有时间字段使用带时区时间类型；应用层统一按 UTC 写入。
- `MessageRecord.content` 只保存原始消息文本，不在本 step 预留加工结果覆盖位。
- `topic_ids` 虽在此步建列，但本 step 不写入业务值；空数组是合法初始状态。

## 8. Validation Plan

step-1 完成后应执行以下验证：

1. 启动 PostgreSQL，并通过环境变量连接到空数据库。
2. 执行 `alembic upgrade head`，确认迁移成功。
3. 在数据库中检查三张表、外键、唯一约束与索引已创建。
4. 启动 FastAPI 服务，访问 `GET /healthz`，确认数据库正常时返回 `200` 与约定 JSON。
5. 断开数据库或使用错误连接串重新访问 `GET /healthz`，确认返回 `503` 且不暴露数据库异常细节。
6. 运行最小测试集，至少覆盖健康检查成功路径。

如果第 3 步发现数据库对象缺失或约束与本文件不一致，应先修正迁移，再进入 step-2；不得在导入逻辑中补偿基础 Schema 缺口。

## 9. Rejected Alternatives

- 直接在仓库根目录放置 FastAPI 应用，而不使用 `backend/` 子目录。该方案会弱化后端边界，并使 Console 集成契约与服务代码混在仓库根层级，不符合最小返工原则。
- 在 step-1 即引入异步 SQLAlchemy。该方案不能为当前 DoD 提供直接收益，只会增加初始化复杂度。
- 将 `platform`、`role` 做成 PostgreSQL 原生枚举类型。当前阶段优先选择 `TEXT + CHECK`，以减少未来演进时的迁移摩擦。
- 将 `topic_ids` 延后到 step-5 再加列。该方案会导致 step-5 修改基础消息契约；当前一次性建立列更符合上游标准化 Schema。

## 10. Assumptions and Risks

- 默认本地 PostgreSQL 版本支持 `JSONB`、数组类型与 `TIMESTAMPTZ`。
- step-2 可能在 Gemini Web 原始数据中发现更多平台专属字段；这些字段应先进入 `metadata`，不在 step-1 扩展核心列。
- step-3 的关键词检索若基于真实数据出现性能问题，应在 step-3 内针对实际查询模式补充索引，而非在 step-1 预先猜测。

## 11. Deviations

无。当前 step 计划与 `./OVERVIEW.md` 保持一致，不需要向 Appendix A 追加 deviation 记录。
