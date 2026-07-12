---
step: step-4
title: memory-api-contract 与 Memory 视图 API
version: v0.2
status: completed
last_updated: 2026-07-12
derives_from: ./OVERVIEW.md#step-4--memory-api-contract-与-memory-视图-api
---

# step-4 — memory-api-contract 与 Memory 视图 API

## 1. 目标

起草 `memory-api-contract.md`，实现 timeline、跨源 memory search、memory item detail 三类只读 API，并把 `console-api-contract.md` 归档。

目标、交付物、Step DoD、scope ceiling 均以 `OVERVIEW.md` §4.4 为准，本文档不重定义，只展开实现层设计。

## 2. 现状与输入依赖

- 输入依赖（step-2 或 step-3 至少一个完成）已满足：Gemini Web 导入已落 v0.2 schema（commit `47381ea`），主库中存在 `gemini_activity` 粒度的三层数据。step-2 文档状态尚未翻 `completed`，不阻塞本步。
- 三层链接约定（由 step-2 writer 确立，step-3 沿用）：`MemoryItem.source_event_ids` 数组指向 `SourceEvent.id`；`SourceEvent.raw_evidence_ids` 与 `MemoryItem.raw_evidence_ids` 数组指向 `RawEvidence.id`；三层共享 `(source_system, source_id)` 幂等 key（Gemini 三层同值；ChatGPT / Claude 中 `MemoryItem.source_id` 为 conversation 级、`SourceEvent.source_id` 为 turn 级）。
- v0.1 读端点（`/conversations`、`/search`、`/topics`，见 `app/api/`）仍基于旧三表运行；`main.py` 已注册 CORS（GET-only）与统一 500 handler。
- `privacy_class` 仅存在于 `RawEvidence` 与 `MemoryItem`，**`SourceEvent` 无此列**——timeline 的 `privacy_class` 过滤需派生（见 §4.2）。
- 本步契约有两个已知消费方：Console Memory 页面（迁移节奏由 Console 决定）与计划中的 MCP server 适配层（`docs/TODO.md`，触发条件即本契约冻结）。契约需按"会被机器客户端消费"的标准编写：字段语义、过滤语义、排序与分页语义全部显式。

## 3. 范围说明

Scope ceiling 照搬 OVERVIEW：不实现写入端点（step-5）；不实现 Console 前端；不引入认证。本步内的补充澄清：

- 不修改任何 DB schema，不新增迁移：三个端点均为只读，现有索引在本地数据规模下足够（见 §4.5 性能注记）。
- 不动 v0.1 读端点代码：保留原样运行，仅在新契约中声明 deprecated（见 §4.6）。
- Topic 端点不在本步实现，但新契约文档预留 Topic 章节占位，供 step-6 追加。

## 4. 设计决策

### 4.1 端点布局与模块

新增三个端点，统一挂在 `/memory` 前缀下，避免与 v0.1 端点（`/search` 等）冲突：

```http
GET /memory/timeline
GET /memory/search
GET /memory/items/{id}
```

- 实现集中在新模块 `app/api/memory.py`（单一 router，`prefix="/memory"`），在 `main.py` 注册。
- 响应模型集中在新模块 `app/schemas/memory.py`。
- 不复用 `app/schemas/search.py` 等 v0.1 schema：旧 schema 与旧契约同进退，混用会让归档边界模糊。

### 4.2 Timeline API

事件源为 `SourceEvent` 表（OVERVIEW DoD「查询事件」即此层；`captured_at` 兜底排序也只有该层具备）。

**Query 参数**：`source_system`、`kind`、`project`、`privacy_class`（均精确匹配，可选）；`occurred_from` / `occurred_to`（ISO 8601，可选）；`limit`（1..100，默认 20）/ `offset`（≥0，默认 0）。

**排序**：`occurred_at DESC NULLS LAST → captured_at DESC → id ASC`（稳定分页）。默认新事件在前；`occurred_at` 为 `null` 的事件按 `captured_at` 兜底排在末尾，符合 OVERVIEW DoD #7 的排序语义。

**时间过滤语义**：`occurred_from` / `occurred_to` 只作用于 `occurred_at`；`occurred_at` 为 `null` 的事件在任一时间参数出现时被排除（`captured_at` 是导入时间，可能晚于真实发生时间数年，用它兜底参与时间过滤会产生语义错误的命中）。该语义在契约中显式写明。

**`privacy_class` 派生**：`SourceEvent` 无 `privacy_class` 列，事件的有效 privacy_class 定义为其 `raw_evidence_ids` 关联的全部 `RawEvidence` 中**最严格**的一档（`public < personal < sensitive < secret`，取 max）。实现为 SQL 关联子查询（`CASE` 映射严重度后取 `MAX`，`re.id = ANY(se.raw_evidence_ids)`），过滤与响应字段共用该派生值。

- 被否决的替代：把事件的 privacy_class 取自聚合它的 `MemoryItem`——反向数组 join 无索引支撑，且语义上证据层才是 privacy 的权威来源（与 PROTOCOLS.md §二一致）。

**响应字段**（`TimelineEvent`）：`source_event_id`、`kind`、`source_system`、`source_id`、`actor`、`project`、`summary`、`occurred_at`、`captured_at`、`privacy_class`（派生值）、`memory_item_id`（可空，供跳转 detail）。响应外层：`{ events, total, limit, offset }`。

**`memory_item_id` 反查**：对当前页（≤100 条）的事件 id，单条查询 `SELECT mi.id, se_id FROM memory_item mi, unnest(mi.source_event_ids) AS se_id WHERE se_id = ANY(:page_event_ids)` 完成映射；无归属时为 `null`。**唯一归属 invariant**：step-2 / step-3 writer 保证一个事件仅被一条 `MemoryItem` 聚合，但该数组关系无 DB 唯一约束兜底，反查实现必须确定性处理多归属：查询追加 `ORDER BY mi.id ASC`，字典构建时先写入者保留（即多归属取 `mi.id` 最小者），并以多归属 fixture 测试该确定性行为（见 §7）。不为此加 GIN 索引（见 §4.5）。

### 4.3 Memory Search API 与 `MemoryItemHit`

搜索作用于 `MemoryItem` 层（OVERVIEW DoD #6 的「跨四种 kind」由 MemoryItem 天然满足：四种 kind 的事件都聚合为 MemoryItem，搜索不感知 kind）。沿用 v0.1 的规则式 ILIKE 实现思路（但修正通配符语义，见下），不引入 FTS / 向量（版本 Non-Goal）。

**Query 参数**：`q`（必填，trim 后非空，否则 422）；`memory_type`、`source_system`（精确匹配，可选）；`limit`（1..100，默认 20）/ `offset`。

**匹配与去重**：对 `title` / `content` / `summary` 三字段 ILIKE，**按字面量匹配**：构造模式前先转义 `q` 中的 `\`、`%`、`_`（`ILIKE '%<escaped>%' ESCAPE '\'`）。v0.1 实现未转义，用户输入中的 `%` / `_` 被当作通配符，而 snippet 按字面量查找命中位置，二者不一致（匹配命中但摘录退化为开头截断）；新 API 不沿用该行为，契约 §8 写明字面量语义，并补特殊字符测试（见 §7）。同一 `MemoryItem` 多字段命中时按 `title > content > summary` 优先级保留一条，`match_type` 取值 `title` / `content` / `summary`。`snippet` 沿用 v0.1 的 200 字符窗口算法（命中词前后各 100 字符，截断处加 `...`）；`title` 命中时 `snippet` 为 `null`。

**排序**：`occurred_at DESC NULLS LAST → updated_at DESC → id ASC`（末位唯一键 tie-breaker，保证同时间戳记录的 offset 分页不重复、不遗漏，与 timeline 对齐）。`total` 为去重后总数（全量物化后切片，见 §4.5）。

**`MemoryItemHit` schema**（OVERVIEW DoD #6 的字段下限全覆盖）：

```python
class MemoryItemHit(BaseModel):
    memory_item_id: str          # detail 跳转标识：GET /memory/items/{id}
    memory_type: str
    title: str | None
    snippet: str | None
    occurred_at: datetime | None
    source_system: str
    source_id: str               # 来源对账标识：与 source_system 组成 MemoryItem 层幂等 key
    privacy_class: str
    match_type: Literal["title", "content", "summary"]
```

- DoD 中独立列出的「跳转标识」由 `memory_item_id` 承担（指向 `GET /memory/items/{id}`，详情即三层追溯链入口）。`source_id` 仅作**来源对账标识**：`(source_system, source_id)` 是 MemoryItem 层自身的幂等 key，可与源平台导出对账；但它**不能**跨三层互查——ChatGPT / Claude 中 MemoryItem 的 `source_id` 为 conversation 级、SourceEvent 为 turn 级（见 §2），同一 key 在不同层指向不同粒度的实体。
- 被否决的替代：`matched_source_event_id`（事件级锚点，类比 v0.1 search 的 `message_id`）。需要对 `SourceEvent.summary` 做第二轮搜索并经无索引的反向数组 join 归并，复杂度不匹配当前消费方需求。**not doing（v0.2 内）**；触发条件：Console Memory 迁移后提出事件级定位需求时再评估，届时一并补 `memory_item.source_event_ids` 的 GIN 索引。

### 4.4 Memory Item Detail API 与追溯链

`GET /memory/items/{id}` 返回单条 `MemoryItem` 全字段 + 聚合的 `SourceEvent` 序列 + `RawEvidence` 描述符，三层追溯链一次取全：

- **顶层**：`MemoryItem` 全部业务字段（`id`、`memory_type`、`source_system`、`source_id`、`title`、`content`、`summary`、`topic_ids`、`project_ids`、`importance`、`privacy_class`、`evidence_cutoff_date`、`occurred_at`、`created_at`、`updated_at`、`metadata`）。
- **`events` 数组**（`SourceEventView`）：按 `source_event_ids` 数组原序返回（实现：`unnest(source_event_ids) WITH ORDINALITY` join 后按 ordinality 排序）。step-3 §8 规定该数组顺序与对话 turn 顺序一致且为详情 API 的回放依据，是回放顺序的唯一权威来源；**不按时间重排**——相同或为空的 `occurred_at` 会打乱对话回放。每条含每条含 `id`、`kind`、`source_id`、`actor`、`project`、`summary`、`occurred_at`、`captured_at`、`raw_evidence_ids`、`refs`。
- **`evidence` 数组**（`RawEvidenceDescriptor`）：MemoryItem 与各事件引用的 `RawEvidence` id 并集去重后的**描述符**列表，每条含 `id`、`source_type`、`source_id`、`captured_at`、`occurred_at`、`evidence_cutoff_date`、`raw_format`、`is_reference_only`、`raw_ref`、`size_bytes`、`checksum`、`privacy_class`。客户端经 `events[].raw_evidence_ids` → `evidence[].id` 自行关联，避免嵌套重复。

**`raw_body` 不返回**：原文可达数十 KB 且 detail 是高频视图；描述符（含 `checksum` 与 `raw_ref`）已满足"追溯链保留"的 DoD 要求。独立的原文读取端点（如 `GET /memory/evidence/{id}`）**deferred**：触发条件为 MCP 适配层的「来源回溯」工具需要原文时，已登记 `docs/TODO.md`。

id 不存在时返回 `404 { "detail": "Memory item not found" }`。

### 4.5 分页、错误状态与性能注记

- **分页**：三端点统一 `limit` / `offset`（放弃 v0.1 list 的 `page` / `page_size`，新契约内部不混用两套分页词汇；timeline 与 search 的响应外层结构对齐）。
- **错误状态**：沿用 v0.1 契约风格逐场景列表——离线（无响应）、5xx（`Internal server error`，不透传）、空结果（HTTP 200 + 空数组，非错误）、404（item 不存在）、422（`q` 空白：`Search query must not be blank`；枚举型参数非法值由 FastAPI 默认 validation error 处理）、**权限不足**（OVERVIEW DoD #4 要求显式列出：v0.2 读 API 无认证，不产生 401/403；`privacy_class` 是查询过滤条件而非授权控制，该澄清在契约 §7 显式写明）。
- **性能注记**（契约不承诺，实现知悉即可）：timeline 的 privacy 派生子查询、search 的全量物化 `total`、detail 的 `unnest` 反查均按本地单用户数据规模（万级行）设计，不加索引、不做计数优化；若 timeline P95 显著退化，再评估为 `memory_item.source_event_ids` 增加 GIN 索引（届时需迁移）。

### 4.6 契约文档结构与 v0.1 归档

`docs/memory-api-contract.md` 章节结构沿用 v0.1 契约的成熟版式：

1. 定位（取代 `console-api-contract.md`；消费方：Console Memory、MCP 适配层等机器客户端）
2. 连接信息（沿用 v0.1：`localhost:8000`、GET-only、无认证；写入契约指向 `WRITE_CONTRACT.md`）
3. 公共语义与开放枚举登记——**`source_event_kind` 登记表落在此处**（step-1 DoD #3 要求的登记点）：`conversation_turn` / `gemini_activity` / `reading_signal` / `work_journal_event`；同节登记 `memory_type` 推荐值、`privacy_class` 语义（引用 workspace `PROTOCOLS.md` §二，不复制）、`occurred_at` / `captured_at` / `evidence_cutoff_date` 三字段分工
4. Timeline API（§4.2 的契约化表述）
5. Memory Search API 与 `MemoryItemHit`（§4.3）
6. Memory Item Detail API（§4.4）
7. 错误状态契约（v0.1 风格场景表）
8. 格式约定（时间戳 ISO 8601、`null` 语义、`snippet` 语义、`metadata` 不承诺内部 key）
9. Topic Views——占位章节，标注「step-6 追加」
10. Deprecated：v0.1 端点（`/conversations`、`/search`、`/topics` 保留只读、不再演进；物理移除 **blocked**，挂 v0.1 三表 backup 窗口决策——OVERVIEW §6 open question，v0.3 OVERVIEW 起草时确认）
11. 不在本契约内（写入端点、raw 原文读取、认证、Console 实现细节）
12. 变更历史

**归档操作**：`git mv docs/console-api-contract.md docs/archived/console-api-contract.md`；移动后在文件头注记替代关系已存在（v0.1 契约首部已有指向说明，无需改写正文）；grep 仓库内对旧路径的引用并同步更新。

## 5. 文件影响

| 操作 | 路径 |
|---|---|
| 新增 | `docs/memory-api-contract.md` |
| 新增 | `backend/app/schemas/memory.py` |
| 新增 | `backend/app/api/memory.py` |
| 新增 | `backend/tests/api/test_memory_timeline.py` / `test_memory_search.py` / `test_memory_item_detail.py`（+ 三层数据 fixture，置于 `tests/api/conftest.py` 或复用现有 fixtures） |
| 新增 | `backend/tests/api/test_v01_routes_smoke.py`（v0.1 旧路由最小 smoke，见 §7 回归） |
| 修改 | `backend/app/main.py`（注册 memory router） |
| 修改 | `docs/TODO.md`（raw 原文端点 deferred 登记；step-4 完成后更新 Gemini 条目的「后续」行） |
| 移动 | `docs/console-api-contract.md` → `docs/archived/` |

无 Alembic 迁移、无模型改动。

## 6. 实施阶段

- **Phase A — 契约起草**：完成 `docs/memory-api-contract.md` 全文（§4.6 结构）。文档先行，端点实现以契约为验收基准。
- **Phase B — 端点与测试**：`schemas/memory.py` → `api/memory.py` → 三组 API 测试；以 step-2 已导入的真实 Gemini 数据做一次手动 smoke（timeline 出 activity、search 命中、detail 追溯到 `RawEvidence`）。
- **Phase C — 归档与收尾**：旧契约 `git mv` 归档、引用更新、`docs/TODO.md` 更新、step-4 状态翻转。

Phase A 与 B 可在同一 PR；Phase C 依赖 A/B 完成。

## 7. 测试计划

fixture 直接构造三层行（含 `reading_signal` / `work_journal_event` 两种 kind 的合成数据——其真实写入端点在 step-5，DoD #6 的跨 kind 验证不依赖 step-5）：

- **timeline**：默认排序（`occurred_at DESC NULLS LAST`，null 落尾按 `captured_at`）；`source_system` / `kind` / `project` / `privacy_class` 各过滤器；时间过滤排除 null `occurred_at`；privacy 派生取多证据最严格档；`memory_item_id` 反查（含无归属为 `null`、多归属取 `mi.id` 最小的确定性行为）；分页稳定性；空库 200 空数组。
- **search**：title / content / summary 三种命中与 `match_type` 优先级去重；snippet 窗口与 `...` 截断；`q` 含 `%` / `_` / `\` 时按字面量匹配且 snippet 一致；同 `occurred_at` 多条记录跨页分页不重复不遗漏（`id ASC` tie-breaker）；`memory_type` / `source_system` 过滤；跨四种 kind 的 MemoryItem 均可命中；`q` 空白 422；无结果 200 空数组。
- **detail**：三层字段完整性；`events` 按 `source_event_ids` 数组原序返回（fixture 含时间戳乱序 / 相同 / 为空的事件，验证不被时间重排）；`evidence` 并集去重且不含 `raw_body`；reference-only 证据的 `raw_ref` 透出；404。
- **回归**：现有 v0.1 API 测试多数已因写路径退役被永久 skip，「全量通过」不构成有效验证。改为：(a) 运行现有 v0.1 测试，确认非 skip 用例（如 `q` 空白 422）通过且预期 skip 清单无变化；(b) 新增最小 smoke 测试 `tests/api/test_v01_routes_smoke.py`，验证 `/conversations`、`/search`、`/topics` 路由仍注册、空库 / 无参场景的响应码与响应外层结构与旧契约一致（只新增测试文件，不触碰旧路径代码，不违反 §3 范围约束）。

## 8. Step DoD 对照

| OVERVIEW DoD | 由谁满足 |
|---|---|
| 1. Timeline 按 source / time / project / privacy_class 过滤，默认排序 `occurred_at NULLS LAST → captured_at` | §4.2 |
| 2. Search 跨四 kind 返回 `MemoryItemHit`，字段下限 | §4.3（跨 kind 由 MemoryItem 层天然满足 + 合成 fixture 验证） |
| 3. Detail 返回 MemoryItem + SourceEvent 序列 + RawEvidence 追溯链 | §4.4 |
| 4. 错误状态显式列出，沿用 v0.1 风格 | §4.5 / 契约 §7 |
| 5. 旧契约归档；Console 可基于新契约迁移 | §4.6 / Phase C（迁移节奏由 Console 决定，OVERVIEW §6） |

## 9. 延后与不做汇总

| 事项 | 分类 | 去向 / 触发条件 |
|---|---|---|
| raw 原文读取端点（`GET /memory/evidence/{id}` 类） | deferred | MCP 适配层来源回溯工具需要原文时；已登记 `docs/TODO.md` |
| 搜索结果事件级锚点（`matched_source_event_id`） | not doing（v0.2） | Console 迁移后提出事件级定位需求时再评估 |
| v0.1 读端点物理移除 | blocked | v0.1 三表 backup 窗口决策（OVERVIEW §6，v0.3 OVERVIEW 起草时确认） |
| Topic 端点迁移 | deferred | step-6（契约预留占位章节） |
| Console Memory 前端迁移 | 不在 PCE 范围 | Console 项目自行决定（OVERVIEW §6） |

## 10. 假设与开放风险

- 假设 step-3 落库的 ChatGPT / Claude `MemoryItem.content` 为多轮聚合文本，ILIKE 可直接命中；契约只承诺「content 参与搜索」，不承诺其内部格式。
- timeline privacy 派生与 search 全量物化在数据量增长后可能退化；触发条件见 §4.5 性能注记，v0.2 内不预优化。
- `secret` 档按 PROTOCOLS.md 不应入主库，契约中 privacy_class 过滤仍接受该值（防御性），但不为其设计专门行为。
