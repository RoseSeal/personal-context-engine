---
step: step-3
title: 后端 API（列表、详情、关键词检索）
last_updated: 2026-05-17
status: pending review
source_overview: ./OVERVIEW.md
---

# step-3 — 后端 API（列表、详情、关键词检索）

## 1. Anchored Step Entry

- **Objective:** 提供 Conversation 列表、单条详情（含消息序列）以及关键词检索三个 REST 端点，供前端直接消费。
- **Input dependencies:** step-2（数据已可导入并存储）。
- **Deliverables:** 三个 REST API 端点（conversation list、conversation detail、keyword search），OpenAPI schema 或接口文档。
- **Step DoD:**
  1. `GET /conversations` 返回分页 conversation 列表，包含 title、platform、时间戳等基本字段。
  2. `GET /conversations/{id}` 返回单条 conversation 的完整消息序列，消息按时间顺序排列。
  3. `GET /search?q=<keyword>` 在 conversation title 与 MessageRecord content 中执行关键词匹配，返回相关结果。
  4. 三个端点均有基本错误处理，不向客户端暴露数据库内部错误。
- **Scope ceiling:** 不实现向量检索，不实现 topic 相关端点，不实现前端页面。

本文件将 `./OVERVIEW.md` 中的 step-3 展开为实现级执行计划，不重定义 step 边界、DoD 或版本范围。

---

## 2. Current State

step-2 已完成（2026-05-05）。三张核心表已建立并填充：784 条 `Conversation`、1,564 条 `MessageRecord`（784 条 user、780 条 assistant），以及对应 `RawArchiveItem`。HTML 活动块解析为 `MessageRecord.timestamp` 提供了时间戳（解析 `YYYY年M月D日 HH:mm:ss GMT+08:00` 并转为 UTC），少数消息的 timestamp 可能为 null。

`app/main.py` 当前仅挂载 `health_router`（`GET /healthz`）。业务 API 路由框架尚未建立——这是 step-3 的核心产出。

数据库采用同步 SQLAlchemy 2.x（`SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)`），step-3 在此基础上建立 FastAPI 依赖注入式会话管理。

---

## 3. Scope and Non-Goals

### In Scope

- `GET /conversations`：分页返回 Conversation 摘要列表，支持 `platform` 精确过滤与 `updated_at` 倒序默认排序。
- `GET /conversations/{id}`：返回单条 Conversation 详情及其完整消息序列（按 timestamp 升序）。
- `GET /search?q=<keyword>`：在 conversation title 与 message content 中执行大小写不敏感关键词匹配，返回去重后的 conversation 级结果，含匹配类型与内容摘录。
- Pydantic response schema（在 `app/schemas/` 下集中定义）。
- 路由注册至 `app/main.py`。
- 集成测试覆盖三个端点的核心路径。

### Deferred

- topic 相关端点（`GET /topics`、`GET /topics/{id}/conversations`）：延后至 step-5。
- Console 集成契约的完整字段规范与错误状态约定：延后至 step-4；本 step 建立实现，step-4 在此基础上补充契约文档。若 step-4 发现字段缺口，在 step-4 文件中以偏差记录方式说明并在 step-3 内修补。
- 搜索性能优化（GIN tsvector 索引、全文检索）：延后至后续偏差处理；step-3 不新增迁移或数据库对象。若实际测试中关键词检索响应时间超过 500ms，应记录为 active deviation，并在后续 step 或修订版中通过迁移补充索引。
- 消息分页（`GET /conversations/{id}/messages?page=...`）：延后至 v0.2+；触发条件为出现单 conversation 消息数超过几百条且响应体过大的实际需求。

### Not Doing

- 向量检索与语义匹配：不在 v0.1 范围内。
- 搜索结果相关性评分：关键词匹配不提供 relevance score，采用固定排序（title 匹配优先，然后按 updated_at 倒序）。
- 前端页面与 Console 实现：PCE 仓库不维护独立前端。
- 写入、更新或删除端点：step-3 仅提供只读 API。

---

## 4. Design Decisions

### 4.1 路由框架与注册

新增两个 `APIRouter`，分别位于 `app/api/conversations.py` 和 `app/api/search.py`，在 `app/main.py` 中注册：

```python
from app.api.conversations import router as conversations_router
from app.api.search import router as search_router

app.include_router(conversations_router)
app.include_router(search_router)
```

端点路径与 DoD 保持一致：`/conversations`、`/conversations/{id}`、`/search`。不引入版本前缀（如 `/api/v1/`）——当前版本仅服务本地 Console 集成，路径无需版本隔离；若 step-4 在契约制定时有需要，以偏差记录方式在 step-4 文件中说明并统一引入，step-3 不预判。

### 4.2 数据库会话依赖注入

在 `app/db/deps.py` 中定义 FastAPI 依赖函数：

```python
def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

各路由通过 `Depends(get_db)` 注入会话，不手动管理会话生命周期。

### 4.3 Pydantic Response Schemas

Response schema 集中于 `app/schemas/`，使用 `model_config = ConfigDict(from_attributes=True)` 支持 ORM 对象直接序列化。ORM 模型中 `metadata_` 属性（数据库列名为 `metadata`）在 schema 中通过 field alias 或 `model_validator` 映射为响应 JSON 的 `metadata` 键。所有时间字段序列化为 ISO 8601 UTC 字符串。

**Conversation 列表摘要：**
```python
class ConversationSummary(BaseModel):
    id: str
    platform: str
    source_conversation_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None

class ConversationListResponse(BaseModel):
    items: list[ConversationSummary]
    total: int
    page: int
    page_size: int
```

**Conversation 详情（含消息序列）：**
```python
class MessageResponse(BaseModel):
    id: str
    role: str                    # "user" | "assistant"
    content: str
    timestamp: datetime | None
    source_message_id: str | None
    topic_ids: list[str]

class ConversationDetailResponse(BaseModel):
    id: str
    platform: str
    source_conversation_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None
    metadata: dict               # 映射自 ORM 的 metadata_ 字段
    messages: list[MessageResponse]
```

`MessageRecord.importance` 与 `MessageRecord.metadata_` 不在 `MessageResponse` 中暴露——v0.1 阶段这两个字段均无业务值，不引入响应体噪音；step-4 若有需求，以偏差记录方式补充。

**搜索结果：**
```python
class SearchResultItem(BaseModel):
    conversation_id: str
    title: str | None
    platform: str
    started_at: datetime | None
    updated_at: datetime | None
    match_type: Literal["title", "content"]
    snippet: str | None          # content 匹配时提供，最多 200 字符
    message_id: str | None       # content 匹配时提供，可用于跳转

class SearchResponse(BaseModel):
    query: str
    results: list[SearchResultItem]
    total: int
```

### 4.4 Conversation List：分页与排序

- 分页参数：`page`（从 1 起，默认 1）、`page_size`（默认 20，上限 100）。
- 默认排序：`ORDER BY updated_at DESC NULLS LAST`。
- 可选过滤：`platform` 精确匹配（`?platform=gemini_web`）；本 step 不预扩展其他过滤维度。
- `total` 通过独立 `SELECT COUNT(*)` 计算，与数据查询分开执行，两次查询使用相同过滤条件。

### 4.5 Conversation Detail：消息排序

消息按 `ORDER BY timestamp ASC NULLS LAST, role_order ASC, source_message_id ASC NULLS LAST` 排序，其中 `role_order` 为查询层计算值：`user = 0`、`assistant = 1`。

step-2 的 HTML 活动块会为同一 activity 的 `user` 与 `assistant` 消息写入相同 timestamp，并生成 `"{source_conversation_id}:user"` / `"{source_conversation_id}:assistant"` 形式的 `source_message_id`。因此不能仅依赖 `source_message_id ASC` 作为同 timestamp 的稳定排序键，否则字典序会把 assistant 排在 user 前面。step-3 必须在查询中加入 role order，保证真实导入数据的消息回放顺序为 user → assistant。

step-2 为无原生消息 ID 的 JSON 消息生成了 `"{source_conversation_id}:{index}"` 格式的 `source_message_id`，同一 conversation 内的此类消息在 timestamp 相同且 role 相同的情况下按此字段字典序排列。已知约束：当单 conversation 同 role、同 timestamp 消息数超过 9 条时，字典序 `":10"` 小于 `":2"`，顺序不准确。v0.1 的真实 Gemini HTML 数据不触发该边界；若后续版本的数据源产生更长对话，在对应 step 中补充显式 `position` 字段。

消息加载使用 SQLAlchemy 的显式预加载（`selectinload` 或独立查询），不依赖 ORM 延迟加载，确保会话关闭前数据已全部取出。

### 4.6 关键词检索：实现策略

选择 PostgreSQL `ILIKE` 方案，而非 `to_tsvector` / `to_tsquery` 全文检索方案。理由：

- v0.1 数据规模（~1,500 条消息）下，`ILIKE` 全表扫描性能可接受，无需额外 GIN 索引维护开销。
- `ILIKE` 实现简单，直接对应 "关键词匹配" 的 DoD 语义。
- 实际出现性能瓶颈时，应记录 active deviation；索引补充需要 Alembic 迁移，不纳入 step-3 当前实现范围。

搜索逻辑执行两个独立数据库查询，在 Python 层合并去重：

1. **Title 匹配查询：** `WHERE LOWER(c.title) LIKE LOWER('%q%')`，构造 `SearchResultItem(match_type="title", snippet=None, message_id=None)`。
2. **Content 匹配查询：** `JOIN message_records WHERE LOWER(m.content) LIKE LOWER('%q%')`，对同一 conversation 内的多条匹配消息，仅保留 id 最小的一条作为代表（`MIN(m.id)` 或 `ORDER BY m.id ASC LIMIT 1 per conv`），snippet 在 Python 层截取。

合并规则：以 `conversation_id` 为主键去重，title 匹配优先于 content 匹配（若同一 conversation 两者均匹配，保留 title 匹配记录）。去重后结果集按 `updated_at DESC NULLS LAST` 排序，`total` 反映去重后结果数，`limit` / `offset` 在 Python 层应用于排序后结果集。

Snippet 截取逻辑：定位 `content.lower().find(q.lower())` 的匹配位置 `pos`，取 `content[max(0, pos-100) : pos+100]`，并在截断处添加省略号（`...`）。

### 4.7 错误处理

| 场景 | HTTP 状态 | 响应体 |
|---|---|---|
| `GET /conversations/{id}` 对应记录不存在 | 404 | `{ "detail": "Conversation not found" }` |
| `GET /search?q=` 为空白字符串（trim 后为空） | 422 | `{ "detail": "Search query must not be blank" }` |
| 数据库意外异常 | 500 | `{ "detail": "Internal server error" }` |

500 错误通过在 `main.py` 注册自定义 `exception_handler(Exception, ...)` 统一拦截，返回通用消息，不暴露异常堆栈或数据库连接信息。`q` 缺失等参数类型错误使用 FastAPI 默认 validation error；`q.strip()` 后为空的场景由 search 路由显式抛出 `HTTPException(422, "Search query must not be blank")`。

---

## 5. File and Module Impact

### 新增文件

```
backend/app/
  api/
    conversations.py       # GET /conversations 与 GET /conversations/{id} 路由
    search.py              # GET /search 路由
  schemas/
    __init__.py
    conversation.py        # ConversationSummary, MessageResponse,
                           # ConversationListResponse, ConversationDetailResponse
    search.py              # SearchResultItem, SearchResponse
  db/
    deps.py                # get_db 依赖函数
backend/tests/
  api/
    __init__.py
    test_conversations.py  # 列表与详情端点集成测试
    test_search.py         # 搜索端点集成测试
```

### 修改文件

- `backend/app/main.py`：注册 `conversations_router` 与 `search_router`，注册 500 通用异常处理器。

### 不修改文件

- `backend/app/models/`：ORM 模型无需变更。
- `backend/alembic/versions/`：step-3 不新增数据库对象或迁移。
- `backend/app/ingest/`：导入管道不受影响。
- `backend/app/cli/`：CLI 命令不受影响。
- `backend/app/api/health.py`：不修改。

---

## 6. Implementation Plan

### Phase 1 — 基础设施与 Schema

1. 创建 `app/db/deps.py`，实现 `get_db` 依赖函数。
2. 创建 `app/schemas/conversation.py`，定义 `ConversationSummary`、`MessageResponse`、`ConversationListResponse`、`ConversationDetailResponse`；处理 `metadata_` → `metadata` 字段映射。
3. 创建 `app/schemas/search.py`，定义 `SearchResultItem`、`SearchResponse`。

### Phase 2 — Conversation 路由

1. 实现 `app/api/conversations.py`：
   - `GET /conversations`：解析 `page`、`page_size`、`platform` 查询参数；执行 `COUNT(*)` 查询获取 `total`；执行带 `LIMIT`/`OFFSET` 的数据查询，`ORDER BY updated_at DESC NULLS LAST`；返回 `ConversationListResponse`。
   - `GET /conversations/{id}`：查询 Conversation，未找到时抛出 `HTTPException(404)`；显式加载对应 MessageRecord 列表，`ORDER BY timestamp ASC NULLS LAST, role_order ASC, source_message_id ASC NULLS LAST`；返回 `ConversationDetailResponse`。
2. 在 `main.py` 注册 `conversations_router`，注册 500 通用异常处理器。

### Phase 3 — Search 路由

1. 实现 `app/api/search.py`：
   - `GET /search?q=<keyword>&limit=20&offset=0`。
   - 对 `q` 执行 `q.strip()` 并在空值时返回 `{ "detail": "Search query must not be blank" }`（HTTP 422）。
   - 执行 title 匹配子查询与 content 匹配子查询（独立 SQL 执行，各自限制最大返回行数以保护性能）。
   - Python 层合并去重，title 优先，按 `updated_at DESC NULLS LAST` 排序；计算 `total`；应用 `limit`/`offset`。
   - 返回 `SearchResponse`。
2. 在 `main.py` 注册 `search_router`。

### Phase 4 — 集成测试与真实数据验收

1. 在 `tests/api/test_conversations.py` 实现集成测试（依赖 `PCE_TEST_DATABASE_URL`，未设置时跳过）：写入 fixture 数据，覆盖分页、过滤、排序、消息顺序、404 响应。
2. 在 `tests/api/test_search.py` 实现集成测试：覆盖 title 匹配、content 匹配、去重优先级、空结果与空查询。
3. 在本地环境使用已导入的真实数据（784 条 conversation，1,564 条 message）对三个端点执行手动验收：验证分页计数、消息顺序、关键词匹配结果与响应字段完整性。

---

## 7. Constraints and Invariants

- 所有端点只读，不写入或修改任何表数据。
- `GET /search` 的 `q` 参数通过 SQLAlchemy 参数化查询传入数据库，不做字符串拼接，防止 SQL 注入。
- `ConversationDetailResponse.metadata` 对调用方透明暴露，但响应中不包含 `raw_archive_id`（属于内部实现字段）。
- 列表端点的 `total` 与数据查询使用相同过滤条件，不允许两者条件不一致导致计数与结果集不对应。
- Snippet 截取在 Python 层完成，不在 SQL 层使用 `SUBSTRING`，保持查询简单。

---

## 8. API 接口定义

### GET /conversations

**参数：**

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `page` | int ≥ 1 | 1 | 页码，从 1 起 |
| `page_size` | int 1–100 | 20 | 每页条数 |
| `platform` | str | (无) | 精确过滤平台，如 `gemini_web` |

**成功响应 200：**
```json
{
  "items": [
    {
      "id": "...",
      "platform": "gemini_web",
      "source_conversation_id": "...",
      "title": "对话标题或 null",
      "started_at": "2024-01-15T02:30:00Z",
      "updated_at": "2024-01-15T02:30:01Z"
    }
  ],
  "total": 784,
  "page": 1,
  "page_size": 20
}
```

---

### GET /conversations/{id}

**成功响应 200：**
```json
{
  "id": "...",
  "platform": "gemini_web",
  "source_conversation_id": "...",
  "title": "对话标题或 null",
  "started_at": "2024-01-15T02:30:00Z",
  "updated_at": "2024-01-15T02:30:01Z",
  "metadata": {},
  "messages": [
    {
      "id": "...",
      "role": "user",
      "content": "...",
      "timestamp": "2024-01-15T02:30:00Z",
      "source_message_id": "...",
      "topic_ids": []
    },
    {
      "id": "...",
      "role": "assistant",
      "content": "...",
      "timestamp": "2024-01-15T02:30:01Z",
      "source_message_id": "...",
      "topic_ids": []
    }
  ]
}
```

**失败响应 404：**
```json
{ "detail": "Conversation not found" }
```

---

### GET /search

**参数：**

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `q` | str | 必填 | 关键词，trim 后不能为空 |
| `limit` | int 1–100 | 20 | 最多返回结果数 |
| `offset` | int ≥ 0 | 0 | 偏移量 |

**成功响应 200：**
```json
{
  "query": "Python",
  "results": [
    {
      "conversation_id": "...",
      "title": "学习 Python 的对话",
      "platform": "gemini_web",
      "started_at": "2024-01-15T02:30:00Z",
      "updated_at": "2024-01-15T02:30:01Z",
      "match_type": "title",
      "snippet": null,
      "message_id": null
    },
    {
      "conversation_id": "...",
      "title": null,
      "platform": "gemini_web",
      "started_at": "2024-01-10T08:00:00Z",
      "updated_at": "2024-01-10T08:00:05Z",
      "match_type": "content",
      "snippet": "...请解释一下 Python 的装饰器用法...",
      "message_id": "..."
    }
  ],
  "total": 2
}
```

**无结果响应 200（不返回 404）：**
```json
{ "query": "不存在的关键词", "results": [], "total": 0 }
```

**空白查询响应 422：**
```json
{ "detail": "Search query must not be blank" }
```

缺失 `q` 参数或参数类型错误时，使用 FastAPI 默认 validation error 格式。

---

## 9. Test Plan

### 9.1 Conversation List（集成测试）

- 写入 3 条 conversation fixture（2 条 `gemini_web`，1 条 `manual`）：
  - 验证 `GET /conversations` 返回全部 3 条，`total=3`。
  - 验证 `?platform=gemini_web` 返回 2 条，`total=2`。
  - 验证 `page=1&page_size=2` 返回 2 条；`page=2&page_size=2` 返回 1 条。
  - 验证无 conversation 时返回 `{ "items": [], "total": 0 }`。
  - 验证默认排序为 `updated_at DESC`（最新 updated_at 的 conversation 排在首位）。

### 9.2 Conversation Detail（集成测试）

- 写入包含 3 条消息（user → assistant → user，timestamp 递增）的 conversation：
  - 验证 `GET /conversations/{id}` 返回消息数为 3，且按 timestamp 升序排列。
  - 验证 `role`、`content`、`topic_ids` 字段有值且正确。
  - 验证 `metadata` 字段为字典（可为空 dict）。
- 写入包含相同 timestamp 的 HTML 风格消息（user 与 assistant 各一条）：
  - 验证同 timestamp 下 user 消息排在 assistant 消息之前。
- 验证 `GET /conversations/nonexistent-id` 返回 HTTP 404。

### 9.3 Search（集成测试）

- 写入标题含 "Python" 的 conversation（无消息匹配）：
  - 验证 `?q=Python` 返回 1 条结果，`match_type="title"`，`snippet=null`。
  - 验证 `?q=python`（小写）同样匹配（ILIKE 大小写不敏感）。
- 写入标题为 null 但 content 含 "Python" 的 conversation：
  - 验证 `?q=Python` 结果含 `match_type="content"`，`snippet` 非 null，`message_id` 非 null。
- 写入标题与内容均含 "Python" 的 conversation：
  - 验证该 conversation 在结果中 `match_type="title"`（title 优先）。
- 验证 `?q=zzz不存在关键词` 返回 `{ "results": [], "total": 0 }`（HTTP 200，非 404）。
- 验证 `?q=` 与 `?q=%20` 返回 `{ "detail": "Search query must not be blank" }`（HTTP 422）。

集成测试依赖 `PCE_TEST_DATABASE_URL`，未设置时跳过；与 step-2 集成测试保持相同的跳过机制。

---

## 10. Assumptions and Open Risks

- **假定：** 784 条 conversation、1,564 条 message 的规模下，`ILIKE` 全表扫描响应时间在本地 PostgreSQL 上低于 500ms。若实际验收中超出该阈值，应记录 active deviation；索引补充需要 Alembic 迁移，不属于 step-3 当前文件影响范围。
- **假定：** step-4 在制定 Console 集成契约时，本 step 定义的响应字段足以覆盖 conversation list、detail 与 search 视图的基本需求；若发现字段缺口，在 step-4 文件中以偏差记录说明并在 step-3 内修补。
- **已知约束：** `ConversationDetailResponse` 同步加载单 conversation 的所有消息，对消息数异常多的 conversation 可能产生较大响应体。v0.1 的 Gemini HTML 活动块通常每条 conversation 仅 2 条消息，该问题在实际数据中不触发；v0.2+ 若有需要，届时评估是否引入消息分页。
- **已知约束：** `source_message_id ASC` 作为同 timestamp、同 role 消息的辅助排序键，当同 conversation 内存在超过 9 条同 role、同 timestamp 消息时，字典序不等于数值序。v0.1 数据结构不触发此边界，记录于此供后续版本参考。

---

## 11. Deviations

无。当前 step 计划与 `./OVERVIEW.md` 保持一致，不需要向 Appendix A 追加 deviation 记录。
