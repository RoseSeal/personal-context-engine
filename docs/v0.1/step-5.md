---
step: step-5
title: 基础 Topic 标注与 Console Topic 契约
last_updated: 2026-05-20
status: pending review
source_overview: ./OVERVIEW.md
---

# step-5 — 基础 Topic 标注与 Console Topic 契约

## 1. Anchored Step Entry

- **Objective:** 为已导入的 conversation/message 实现基于规则或关键词的基础 topic tagging，并提供 Console 可消费的 topic 浏览 API。
- **Input dependencies:** step-3（后端 API 框架就位，可添加 topic 端点）、step-4（Console 集成契约就位）。
- **Deliverables:** Topic tagging 逻辑（后端），topic 相关 API 端点（topic list、topic detail），Console topic 视图所需字段契约。
- **Step DoD:**
  1. 已导入的 conversation/message 可自动或批量获得基础 topic 标注。
  2. `GET /topics` 返回可用 topic 列表。
  3. `GET /topics/{id}/conversations` 返回该 topic 下的 conversation 列表。
  4. Topic API 响应字段足以支撑 Console 展示 topic 列表，并进入某 topic 查看归组的 conversation。
  5. Topic 标注不使用向量检索或 LLM 调用，仅使用规则或关键词匹配。
- **Scope ceiling:** 不实现 topic 路由、向量检索或图结构；不实现 insight 或 summary。

本文件将 `./OVERVIEW.md` 中的 step-5 展开为实现级执行计划，不重定义 step 边界、DoD 或版本范围。

---

## 2. Current State

step-3 已完成，路由框架就绪：`app/api/`（conversations、search、health）、`app/schemas/`、`app/db/deps.py` 均已落地。step-4 已产出 `docs/v0.1/console-api-contract.md`，其 §8 明确将 topic 视图契约延后至 step-5。

现有 Schema 中，`message_records.topic_ids TEXT[] NOT NULL DEFAULT '{}'` 已在 step-1 建立，当前所有记录的 topic_ids 为空数组。`conversations` 表无 `topic_ids` 列。尚无 `topics` 表。

step-5 的起点：数据已导入（784 条 conversation，1564 条 message），API 框架可直接复用，topic 数据层和标注逻辑需从零建立。

---

## 3. Scope and Non-Goals

### In Scope

- 数据库 Schema 扩展：新建 `topics` 表，为 `conversations` 表新增 `topic_ids TEXT[]` 列，新增 GIN 索引。
- Topic 定义：在代码配置中维护初始 topic 集合（7 个预定义 topic），并在 OVERVIEW §6 的 Open Questions 中回答"具体规则集"。
- Tagging 逻辑：基于关键词大小写不敏感子串匹配，对每条 conversation 全文（title + 所有 message content）执行批量标注。
- Propagation：conversation 获得的 topic_ids 完整传播至其所有 message_records。
- CLI 命令 `pce-tag`：正式运行时先将 topics 配置写入 DB（幂等 upsert），再对所有 conversation 执行标注；dry-run 仅计算并打印匹配结果，不写 DB；全程可重复运行。
- API 端点：`GET /topics` 与 `GET /topics/{id}/conversations`，注册至 `app/main.py`。
- 更新 `docs/v0.1/console-api-contract.md`：追加 topic list 与 topic conversations 视图的字段契约（step-4 明确留给本 step 补充）。

### Deferred

- Topic 标注在 import 时自动触发：当前 `pce-import` 不触发 topic tagging；用户需在导入后手动运行 `pce-tag`。若后续有自动化需求，由 v0.2+ 中对应 step 评估，触发条件为"存在需要 import-then-tag 的自动化工作流"。

### Not Doing

- Topic 路由与高级路由逻辑（如 conversation 自动分类至最优 topic）：不在 v0.1 范围内。
- 向量检索或 LLM 调用辅助 tagging：不在 v0.1 范围内。
- 图结构（entity 级节点、GraphRAG）：不在本项目 v0.1 规划范围内。
- Insight、summary、timeline：不在 v0.1 范围内。
- `GET /topics/{id}` 单个 topic 详情端点：DoD 未要求，不实现；topic 元信息（name、description）已在 `GET /topics` 列表中返回。
- 用户自定义 topic 的 CRUD 接口：v0.1 topic 集合以代码配置为准，不提供 API 管理。

---

## 4. Design Decisions

### 4.1 数据库 Schema 扩展

step-5 新增一次 Alembic 迁移，包含三项变更：

**新表 `topics`：**
```sql
CREATE TABLE topics (
    id          TEXT PRIMARY KEY,         -- 业务 slug，如 "coding"
    name        TEXT NOT NULL,
    description TEXT,
    keywords    TEXT[] NOT NULL DEFAULT '{}'::text[],
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

**新列 `conversations.topic_ids`：**
```sql
ALTER TABLE conversations
    ADD COLUMN topic_ids TEXT[] NOT NULL DEFAULT '{}'::text[];
```

**新索引：**
```sql
CREATE INDEX ix_conversations_topic_ids
    ON conversations USING GIN(topic_ids);
```

GIN 索引使 `WHERE topic_ids @> ARRAY['coding']` 在 `GET /topics/{id}/conversations` 查询中走索引，不需要全表扫描。`message_records.topic_ids` 已有 GIN 索引的需求并不紧迫（v0.1 不提供按 topic 查询 message 的 API），不在本 step 中为其添加额外索引。

### 4.2 Topic 定义与初始集合

OVERVIEW §6 的 Open Question "Topic tagging 的具体规则集（关键词列表、分类逻辑）由 step-5 确定"在此回答。

Topic 定义维护于 `app/topics/config.py` 的 `TOPIC_DEFINITIONS` 列表，每项为一个 dict，字段与 `topics` 表对应。`pce-tag` 运行时将此列表 upsert 至 DB（以 `id` 为主键，更新 name、description、keywords，不删除已有 topic）。

**v0.1 初始 Topic 集合（7 个）：**

| id | name | 核心关键词（样本，不限于此） |
|---|---|---|
| `coding` | 编程开发 | `python`, `java`, `javascript`, `typescript`, `algorithm`, `debug`, `git`, `sql`, `api`, `backend`, `frontend`, `代码`, `编程`, `算法`, `接口` |
| `ml-ai` | 机器学习与AI | `machine learning`, `deep learning`, `neural network`, `llm`, `gpt`, `bert`, `transformer`, `pytorch`, `tensorflow`, `机器学习`, `深度学习`, `人工智能`, `大模型` |
| `career` | 求职与职业 | `resume`, `interview`, `job`, `career`, `offer`, `internship`, `面试`, `简历`, `求职`, `实习`, `校招`, `内推` |
| `academic` | 学术与研究 | `paper`, `research`, `thesis`, `experiment`, `survey`, `citation`, `论文`, `研究`, `实验`, `学术`, `毕业`, `文献` |
| `math` | 数学与统计 | `math`, `calculus`, `statistics`, `probability`, `linear algebra`, `matrix`, `数学`, `统计`, `概率`, `微积分`, `线性代数` |
| `writing` | 写作与文档 | `write`, `essay`, `email`, `report`, `document`, `draft`, `写作`, `邮件`, `报告`, `文档`, `作文` |
| `life` | 日常生活 | `food`, `health`, `travel`, `fitness`, `recipe`, `生活`, `旅行`, `健康`, `饮食`, `运动` |

关键词匹配规则：全文转小写后执行 `keyword.lower() in full_text`（子串匹配），任意一个关键词命中即为该 topic 匹配。一条 conversation 可同时归入多个 topic。

初始关键词列表不需要穷举——目标是对 v0.1 已导入的 784 条 Gemini Web 对话做到合理分组，后续可修改 `config.py` 后重新运行 `pce-tag` 更新标注。

### 4.3 Tagging 算法

Tagger 核心函数签名：

```python
def match_topic_ids(full_text: str, topics: list[TopicDefinition]) -> list[str]: ...
def tag_conversations(db: Session, dry_run: bool = False) -> TaggingResult: ...
```

执行顺序（Python 层，不依赖 DB 侧全文函数）：

```
1. SELECT * FROM topics → 加载全部 topic 及其 keywords
2. SELECT id, title FROM conversations → 逐条处理
3. for each conversation:
   a. SELECT content FROM message_records WHERE conversation_id = conv.id
      → 拼接为 full_text = (conv.title or "") + " " + " ".join(all contents)
      → full_text = full_text.lower()
   b. matched_ids = [t.id for t in topics if any(kw.lower() in full_text for kw in t.keywords)]
   c. UPDATE conversations SET topic_ids = matched_ids WHERE id = conv.id
   d. UPDATE message_records SET topic_ids = matched_ids WHERE conversation_id = conv.id
4. 非 dry-run 时 COMMIT；dry-run 时不执行 UPDATE 或 COMMIT
5. 返回 TaggingResult(total=n, tagged=k, untagged=n-k)
```

全量覆盖写：每次 tagging 完整覆盖 `topic_ids`，不做增量合并，保证重复运行结果一致。消息级 topic_ids 与其所属 conversation 的 topic_ids 完全一致（完整传播，不做逐消息匹配），简化逻辑并满足 DoD §1。

内存占用：784 条 conversation、平均每条 2 条 message，全量加载 message content 约 < 5 MB，可接受。若未来数据量增大，在对应版本中切换为流式批处理，不需要改变接口。

### 4.4 CLI 命令 `pce-tag`

```
pce-tag [--db-url <url>] [--dry-run]
```

| 参数 | 说明 |
|---|---|
| `--db-url` | 可选，覆盖 `DATABASE_URL` 环境变量 |
| `--dry-run` | 打印每条 conversation 的匹配结果，不执行 topics upsert，不写入 `topic_ids` |

执行顺序：
1. 非 dry-run 时，将 `TOPIC_DEFINITIONS` upsert 至 `topics` 表（`ON CONFLICT (id) DO UPDATE SET name=..., keywords=...`）。
2. dry-run 时，不写入 `topics` 表，直接使用 `TOPIC_DEFINITIONS` 作为匹配规则来源。
3. 调用 `tag_conversations(db, dry_run=args.dry_run)`，打印 `TaggingResult` 摘要。

在 `pyproject.toml` 的 `[project.scripts]` 中注册 `pce-tag = "app.cli.tag_cmd:main"`。

**输出示例：**
```
Seeding topics: 7 topics upserted.
Tagging conversations...
Done. 784 conversations processed: 621 tagged, 163 untagged.
```

### 4.5 Topic API 端点

**`GET /topics`：**

新建 `app/api/topics.py`，包含 `topics_router`。

Response schema `TopicSummary` 与 `TopicListResponse`：

```python
class TopicSummary(BaseModel):
    id: str
    name: str
    description: str | None
    conversation_count: int

class TopicListResponse(BaseModel):
    topics: list[TopicSummary]
```

`conversation_count` 通过 DB 侧 `func.unnest(Conversation.topic_ids)` + `GROUP BY` 一次查询聚合得出，不需要逐 topic 单独 COUNT，也不需要在 Python 层拉取全量 `topic_ids`。GIN 索引作用于 `GET /topics/{id}/conversations` 的 `WHERE topic_ids @> ARRAY[...]` 过滤查询，不覆盖 `unnest + GROUP BY` 这条全量聚合路径。

排序：按 `conversation_count DESC`，count 相同时按 `name ASC`。

**`GET /topics/{topic_id}/conversations`：**

直接复用 step-3 的 `ConversationListResponse` schema，查询条件改为 `WHERE topic_ids @> ARRAY[topic_id]`，支持相同的 `page`/`page_size` 分页与 `updated_at DESC NULLS LAST` 排序。

若 `topic_id` 不在 `topics` 表中，返回 HTTP 404：`{ "detail": "Topic not found" }`。

### 4.6 Console Topic 契约更新

step-4 的 `console-api-contract.md` §8 明确将 topic 视图契约留给 step-5。本 step 执行时，在该文档末尾追加一节，覆盖：

- `GET /topics` 的 response field 表（`topics[].id`、`topics[].name`、`topics[].conversation_count`）。
- `GET /topics/{id}/conversations` 的 response field 表（与 conversation list 视图复用相同字段）。
- Topic 不存在时的 404 状态。
- Topic 下无 conversation 的 200 空状态（`{ "items": [], "total": 0, "page": 1, "page_size": 20 }`）。

同时将 §8 中的 `GET /topics` 与 `GET /topics/{id}/conversations` 两行从"不在本契约内"中移除。

---

## 5. File and Module Impact

### 新增文件

```
backend/
  app/
    topics/
      __init__.py
      config.py          # TOPIC_DEFINITIONS 列表，7 个预定义 topic
      tagger.py          # match_topic_ids、tag_conversations(db, dry_run) 与 TaggingResult
    models/
      topic.py           # Topic ORM model，对应 topics 表
    api/
      topics.py          # GET /topics 与 GET /topics/{id}/conversations 路由
    schemas/
      topic.py           # TopicSummary, TopicListResponse
    cli/
      tag_cmd.py         # pce-tag 入口（argparse + upsert + tagger 调用）
  alembic/versions/
    <revision>_add_topics_and_conversation_topic_ids.py
  tests/
    topics/
      __init__.py
      test_tagger.py     # tagger 单元测试（不依赖数据库）
    api/
      test_topics.py     # topic 端点集成测试
```

### 修改文件

- `backend/app/main.py`：注册 `topics_router`。
- `backend/app/models/conversation.py`：新增 `topic_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))` 字段。
- `backend/app/models/__init__.py`：导出 `Topic`，确保 Alembic metadata 与应用代码可发现模型。
- `backend/app/schemas/conversation.py`：`ConversationSummary`、`ConversationDetailResponse`、`MessageResponse` 均新增 `topic_ids: list[str]` 字段。
- `backend/app/api/conversations.py`：`GET /conversations` 与 `GET /conversations/{id}` 两个端点均输出 `topic_ids` 字段。
- `backend/app/api/search.py`：全文搜索结果去重逻辑改为 `.distinct(Conversation.id)` 以解决 JOIN 展开导致的重复行。
- `backend/pyproject.toml`：新增 `pce-tag = "app.cli.tag_cmd:main"` 脚本。
- `docs/v0.1/console-api-contract.md`：追加 topic 视图契约章节，更新 §8"不在本契约内"。

### 不修改文件

- `backend/app/models/message_record.py`：`topic_ids` 列已存在，无需变更。
- `backend/alembic/versions/<step-1 migration>`：不修改既有迁移。
- `backend/app/ingest/`：不修改。

---

## 6. Implementation Plan

### Phase 1 — Schema 扩展与迁移

1. 新增 `app/models/topic.py`，定义 `Topic` ORM model，对应 `topics` 表。
2. 在 `app/models/conversation.py` 中新增 `topic_ids` 字段（与 `MessageRecord.topic_ids` 保持相同声明风格）。
3. 更新 `app/models/__init__.py` 导出 `Topic`，确保 Alembic metadata 与应用代码可发现模型。
4. 生成 Alembic 迁移：`alembic revision --autogenerate -m "add topics and conversation topic_ids"`，审查生成结果，确认包含 `CREATE TABLE topics`、`ALTER TABLE conversations ADD COLUMN topic_ids`、`CREATE INDEX ... USING GIN`。
5. 本地执行 `alembic upgrade head`，验证三项变更均已落库。

### Phase 2 — Topic Config 与 Tagger

1. 实现 `app/topics/config.py`，填写 §4.2 定义的 7 个 topic（id、name、description、keywords 列表）。
2. 实现 `app/topics/tagger.py`：
   - `TaggingResult` dataclass（total、tagged、untagged）。
   - `match_topic_ids(full_text: str, topics: list[TopicDefinition]) -> list[str]`，作为无数据库纯匹配函数。
   - `tag_conversations(db: Session, dry_run: bool = False) -> TaggingResult`，按 §4.3 算法执行；dry-run 时不执行任何 update 或 commit。
3. 在 `tests/topics/test_tagger.py` 中实现单元测试（不依赖数据库，直接测试 `match_topic_ids()`，验证关键词匹配、多 topic 命中、无命中的边界情况）。

### Phase 3 — CLI 命令

1. 实现 `app/cli/tag_cmd.py`：argparse 解析 `--db-url`、`--dry-run`；非 dry-run 时 upsert topics；调用 `tag_conversations(db, dry_run=args.dry_run)`；打印摘要。
2. 在 `pyproject.toml` 中注册 `pce-tag` 脚本，重装包后验证命令可用。
3. 使用已导入的真实数据执行 `pce-tag --dry-run`，检查每条 conversation 的匹配 topic 合理，再去掉 `--dry-run` 正式写入。

### Phase 4 — Topic API

1. 实现 `app/schemas/topic.py`（`TopicSummary`、`TopicListResponse`）。
2. 实现 `app/api/topics.py`：
   - `GET /topics`：从 DB 读取所有 topic，通过 PostgreSQL `unnest(topic_ids) + GROUP BY` 聚合 conversation_count，按 count DESC、name ASC 排序，返回 `TopicListResponse`。
   - `GET /topics/{topic_id}/conversations`：验证 topic 存在（404 otherwise），查询 `conversations WHERE topic_ids @> ARRAY[topic_id]`，应用分页，返回 `ConversationListResponse`。
3. 在 `main.py` 中注册 `topics_router`。

### Phase 5 — 集成测试与契约更新

1. 实现 `tests/api/test_topics.py`（依赖 `PCE_TEST_DATABASE_URL`，未设置时跳过）：覆盖 §9.2 所列场景。
2. 更新 `docs/v0.1/console-api-contract.md`：追加 topic 视图契约章节，更新 §8。

---

## 7. Constraints and Invariants

- `pce-tag` 每次执行对所有 conversation 和 message 完整覆盖写 `topic_ids`，不做增量合并；重复运行的最终状态与运行一次相同。
- `conversations.topic_ids` 与其所有 `message_records.topic_ids` 在 `pce-tag` 运行后保持严格一致（相同 topic id 集合）；若两者不一致，视为 tagging 过程出现部分失败，应全量重新运行。
- `topics.id` 使用业务 slug（如 `"coding"`），不使用 UUID，使配置文件与数据库记录直接可读。
- Tagger 不修改 `RawArchiveItem`、`Conversation` 的其他字段，不新增 conversation 或 message 记录。
- Topic 标注仅由 `pce-tag` 触发，`pce-import` 不自动触发标注；两者互不依赖。
- `GET /topics/{id}/conversations` 返回格式与 `GET /conversations` 完全一致（复用 `ConversationListResponse`），不引入新的分页或排序约定。

---

## 8. API 接口定义

### GET /topics

**成功响应 200：**
```json
{
  "topics": [
    {
      "id": "coding",
      "name": "编程开发",
      "description": "代码、算法、框架相关对话",
      "conversation_count": 312
    },
    {
      "id": "ml-ai",
      "name": "机器学习与AI",
      "description": "机器学习、深度学习、LLM 相关对话",
      "conversation_count": 198
    }
  ]
}
```

---

### GET /topics/{id}/conversations

**参数：** 同 `GET /conversations`（`page`、`page_size`，默认值相同）。

**成功响应 200：** 与 `GET /conversations` 响应格式完全相同（`ConversationListResponse`）。

**Topic 不存在 404：**
```json
{ "detail": "Topic not found" }
```

**Topic 下无 conversation 200：**
```json
{ "items": [], "total": 0, "page": 1, "page_size": 20 }
```

---

## 9. Test Plan

### 9.1 Tagger 单元测试（无数据库）

构造 `TopicDefinition` 与待匹配文本，直接测试 `match_topic_ids()`，验证：

- 标题含 `"python"` 的 conversation 命中 `coding` topic。
- 消息 content 含 `"面试"` 的 conversation 命中 `career` topic。
- 一条 conversation 的文本同时含 `"machine learning"` 和 `"interview"`，同时归入 `ml-ai` 与 `career`。
- 文本中不含任何 topic 关键词的 conversation，`topic_ids = []`。
- 大小写混合（`"Python"`, `"PYTHON"`）均能命中，验证不区分大小写。
- Dry-run 模式下不执行 topics upsert、不写入 `topic_ids`、不调用 commit：此行为当前仅通过手工执行 `pce-tag --dry-run` 并核对 DB 无变更来验证，自动化测试尚未覆盖 `tag_conversations()` / `upsert_topics()` 的 commit/rollback 路径。

### 9.2 Topic API 集成测试（依赖数据库）

依赖 `PCE_TEST_DATABASE_URL`，未设置时跳过。

写入 fixture：2 条 topic（`coding`、`career`），3 条 conversation（2 条 `topic_ids=["coding"]`，1 条 `topic_ids=["career"]`）。

- 验证 `GET /topics` 返回 2 条 topic，`coding` 的 `conversation_count=2`，`career` 的 `conversation_count=1`；按 count DESC 排序，`coding` 排第一。
- 验证 `GET /topics/coding/conversations` 返回 2 条 conversation，格式与 `GET /conversations` 一致。
- 验证 `GET /topics/career/conversations` 返回 1 条 conversation。
- 验证 `GET /topics/nonexistent/conversations` 返回 HTTP 404。
- 验证某 topic 下无 conversation 时返回 HTTP 200 `{ "items": [], "total": 0, ... }`。
- 验证 `GET /topics/{id}/conversations` 的分页参数（`page`、`page_size`）行为与 conversation list 端点一致。

### 9.3 真实数据验收结果

> **验收数据规模**：7301 条 conversation（v0.1 实现期间累计导入，高于 §2 中记录的初始 784 条起点）。

验收于 2026-05-20 在本地 Docker PostgreSQL 环境（`postgres:16-alpine`）完成：

1. **`pce-tag --dry-run`**：7301 conversations processed，6048 tagged（83%），1253 untagged。各 topic 均有命中，非全零。
2. **`pce-tag` 正式写入**：结果与 dry-run 一致（7301 / 6048 / 1253），7 topics upserted。
3. **`GET /topics`**：7 个 topic 均返回，按 `conversation_count DESC` 正确排序：coding 4194 > math 2058 > life 1974 > academic 1543 > career 1155 > writing 1089 > ml-ai 797。
4. **`GET /topics/coding/conversations`**：返回正确的分页结果，`topic_ids` 字段完整，conversation 语义合理。
5. **`GET /topics/nonexistent/conversations`**：返回 HTTP 404 `{ "detail": "Topic not found" }`，符合预期。
6. **幂等性**：连续运行 `pce-tag` 两次，两次输出（7301 / 6048 / 1253）完全一致。
7. **dry-run 不写入**：dry-run 前后数据库 `topic_ids` 无变化，手工核查通过（自动化测试尚未覆盖此路径，见 §9.1）。

---

## 10. Assumptions and Open Risks

- **已验证（§9.3）：** v0.1 真实数据（7301 条，含历史重复导入；初始起点 784 条见 §2）的关键词分布使 7 个 topic 均获得合理命中（83% tagged，7 个 topic 各有数百至数千条）。命中率分布合理，无需调整 `config.py`。
- **假定：** `GET /topics` 的 `conversation_count` 使用 DB 侧 `unnest + GROUP BY` 聚合，在 v0.1 数据规模下无需额外缓存。若数据量增长，后续版本可评估物化统计表或缓存，不需要改变接口。
- **已知约束：** Topic 定义以 `app/topics/config.py` 为单一来源，修改 config 后须重新运行 `pce-tag` 方可生效；PCE 不提供实时 re-tag 触发机制。
- **已知约束：** 关键词子串匹配会产生误匹配（如 `"math"` 命中包含 `"aftermath"`）；v0.1 对误匹配容忍度较高，不引入词边界或更精确的分词机制；若误匹配率影响实际使用，由 v0.2+ 在对应 step 中补充 word boundary 处理。
- **跨 step 影响：** 本 step 修改 `docs/v0.1/console-api-contract.md`（step-4 产物），须在 Phase 5 内完成更新，确保 step-4 文档在 v0.1 完成时状态完整。

---

## 11. Deviations

无。当前 step 计划与 `./OVERVIEW.md` 保持一致，OVERVIEW §6 的 Open Question"具体规则集由 step-5 确定"已在 §4.2 回答，不需要向 Appendix A 追加 deviation 记录。
