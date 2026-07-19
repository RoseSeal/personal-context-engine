# PCE Memory API Contract

> 本契约自 v0.2 step-4 起生效，取代 `console-api-contract.md`（已归档至 `docs/archived/`）。v0.1 读端点（`/conversations`、`/search`、`/topics`）保留只读运行但不再演进，见 §10。

## 1. 定位

本文档定义 Personal Context Engine（PCE）对外提供的只读 Memory HTTP API 契约，是 v0.2 多源记忆骨架（`RawEvidence` / `SourceEvent` / `MemoryItem` 三层）的唯一读取契约。

已知消费方：

- Console Memory 页面（迁移节奏由 Console 项目决定）
- PCE MCP server 适配层（计划中，见 `docs/TODO.md`）
- 其他机器客户端

本契约按机器客户端可直接消费的标准编写：字段语义、过滤语义、排序与分页语义全部显式，不依赖阅读实现代码。本契约不约束消费方的内部结构、组件命名或框架选择。

## 2. 连接信息

| 项目 | 约定 |
|---|---|
| 默认本地 base URL | `http://localhost:8000` |
| base URL 注入方式 | 消费方通过环境变量或本地配置注入，不硬编码 |
| Content-Type | `application/json` |
| 认证 | 不引入认证机制；远程访问启用时在对应版本中补充 |
| API 风格 | 只读 REST API，全部为 `GET` |
| Health check | `GET /healthz`；兼容旧路径 `GET /health` |
| CORS | 允许本地 dev / Tauri origin 访问只读 GET API |
| 写入契约 | 由 `WRITE_CONTRACT.md` 管理，不在本文档中定义 |

## 3. 公共语义与开放枚举登记

### 3.1 三层数据模型

| 层 | 表 | 角色 |
|---|---|---|
| `RawEvidence` | `raw_evidence` | 原始证据：未经解析的 payload 或其磁盘引用 |
| `SourceEvent` | `source_event` | 解析后的业务事件，引用一条或多条 `RawEvidence` |
| `MemoryItem` | `memory_item` | 加工后的记忆记录，聚合事件与证据 |

链接约定：`MemoryItem.source_event_ids` → `SourceEvent.id`；`SourceEvent.raw_evidence_ids` 与 `MemoryItem.raw_evidence_ids` → `RawEvidence.id`。

`(source_system, source_id)` 是各层自身的幂等 key，可与源平台导出对账；但**不能跨层互查**：ChatGPT / Claude 来源中 `MemoryItem.source_id` 为 conversation 级、`SourceEvent.source_id` 为 turn 级，同一 key 在不同层指向不同粒度的实体（Gemini 三层同值属于特例，消费方不得依赖）。

### 3.2 开放枚举登记

以下枚举为开放集合（DB 层无 CHECK 约束）；本表登记当前已知值，消费方不应硬编码为唯一合法值。

**`source_event_kind`**（`SourceEvent.kind`）：

| 值 | 语义 | 写入方 |
|---|---|---|
| `conversation_turn` | AI 对话单轮 | step-3 importer（ChatGPT / Claude） |
| `gemini_activity` | Gemini Takeout activity 条目 | step-2 importer |
| `reading_signal` | 阅读行为信号 | step-5 写入端点（规划中） |
| `work_journal_event` | 工作日志事件 | step-5 写入端点（规划中） |

**`memory_type`**（`MemoryItem.memory_type`）推荐值：`conversation` / `diary_entry` / `reading_signal` / `work_journal` / `personal_record`。

**`source_system`** 推荐值：`gemini_web` / `chatgpt` / `claude` / `did` / `console_tasks` / `pce`。

**`privacy_class`**：`public` / `personal` / `sensitive` / `secret`，语义与分级规则引用 workspace `docs/PROTOCOLS.md` §二，本契约不复制定义。严格度顺序为 `public < personal < sensitive < secret`。`secret` 档按协议不应进入主库；本契约的过滤参数防御性接受该值，但不为其设计专门行为。

### 3.3 时间字段分工

| 字段 | 语义 |
|---|---|
| `occurred_at` | 源头真实发生时间，由 importer 从原始 payload 提取；可为 `null` |
| `captured_at` | PCE 写入主库时间，DB server-side 生成；不可为 `null` |
| `evidence_cutoff_date` | 平台导出文件的导出时间；缺失为 `null` |

消费方展示时间线时以 `occurred_at` 为主、`captured_at` 为兜底；`captured_at` 是导入时间，可能晚于真实发生时间数年，不得当作发生时间展示。

## 4. Timeline API

### Endpoint

```http
GET /memory/timeline
```

事件源为 `SourceEvent` 层。

### Query Parameters

| 参数 | 类型 | 默认值 | 约束 | 说明 |
|---|---|---|---|---|
| `source_system` | string | 无 | 精确匹配 | 可选来源过滤 |
| `kind` | string | 无 | 精确匹配 | 可选事件类型过滤（§3.2 登记表） |
| `project` | string | 无 | 精确匹配 | 可选项目过滤 |
| `privacy_class` | string | 无 | 精确匹配 | 作用于**派生值**，见下 |
| `occurred_from` | string (ISO 8601) | 无 | — | 只作用于 `occurred_at`，含边界 |
| `occurred_to` | string (ISO 8601) | 无 | — | 只作用于 `occurred_at`，含边界 |
| `limit` | integer | `20` | `1..100` | 单页数量 |
| `offset` | integer | `0` | `>= 0` | 偏移量 |

**时间过滤语义**：`occurred_from` / `occurred_to` 只作用于 `occurred_at`。只要任一时间参数出现，`occurred_at` 为 `null` 的事件一律被排除，不会用 `captured_at` 兜底参与时间过滤。

**`privacy_class` 派生语义**：`SourceEvent` 自身无 `privacy_class`。事件的有效 privacy_class 定义为其关联的全部 `RawEvidence` 中最严格的一档（按 §3.2 严格度取 max）。过滤参数与响应字段共用该派生值。无关联证据的事件派生值为 `null`，且不被任何 `privacy_class` 过滤值命中。

### Response Fields

| JSON path | 类型 | nullable | 说明 |
|---|---|---|---|
| `events` | array | no | 事件列表 |
| `events[].source_event_id` | string | no | 事件唯一标识 |
| `events[].kind` | string | no | §3.2 登记表 |
| `events[].source_system` | string | no | 来源系统 |
| `events[].source_id` | string | no | 事件层来源对账标识 |
| `events[].actor` | string | yes | 行为主体 |
| `events[].project` | string | yes | 关联项目 |
| `events[].summary` | string | yes | 事件摘要 |
| `events[].occurred_at` | string | yes | 真实发生时间 |
| `events[].captured_at` | string | no | 入库时间 |
| `events[].privacy_class` | string | yes | 派生值，见上 |
| `events[].memory_item_id` | string | yes | 聚合该事件的 MemoryItem，用于跳转 detail；无归属为 `null` |
| `total` | integer | no | 满足过滤条件的事件总数（不含分页） |
| `limit` | integer | no | 回显 |
| `offset` | integer | no | 回显 |

### Ordering

`occurred_at DESC NULLS LAST → captured_at DESC → id ASC`。默认新事件在前；`occurred_at` 为 `null` 的事件排在末尾，内部按 `captured_at` 降序。末位 `id ASC` 保证同时间戳记录的 offset 分页稳定（不重复、不遗漏）。消费方不应在客户端重排。

### Empty State

无匹配事件时返回 HTTP 200：

```json
{ "events": [], "total": 0, "limit": 20, "offset": 0 }
```

## 5. Memory Search API

### Endpoint

```http
GET /memory/search?q=<keyword>
```

搜索作用于 `MemoryItem` 层。四种事件 kind 均已聚合为 MemoryItem，搜索不感知 kind。当前实现为规则式子串匹配，不提供全文检索或语义检索。

### Query Parameters

| 参数 | 类型 | 默认值 | 约束 | 说明 |
|---|---|---|---|---|
| `q` | string | 必填 | trim 后不能为空 | 搜索关键词 |
| `memory_type` | string | 无 | 精确匹配 | 可选类型过滤（§3.2 推荐值） |
| `source_system` | string | 无 | 精确匹配 | 可选来源过滤 |
| `limit` | integer | `20` | `1..100` | 单页数量 |
| `offset` | integer | `0` | `>= 0` | 偏移量 |

### Match Semantics

- 匹配字段：`title` / `content` / `summary`，大小写不敏感的子串匹配。
- **字面量语义**：`q` 中的 `%`、`_`、`\` 按字面字符匹配，不具备通配符含义。
- 同一 `MemoryItem` 多字段命中时按 `title > content > summary` 优先级保留一条，`match_type` 标注命中字段。
- `snippet`：`title` 命中时为 `null`；`content` / `summary` 命中时为最多约 200 字符的纯文本片段（命中词前后各 100 字符），被截断的一端以 `...` 标示。消费方不得将其视为完整字段内容。

### Response Fields

| JSON path | 类型 | nullable | 说明 |
|---|---|---|---|
| `hits` | array | no | 去重后的 MemoryItem 级命中 |
| `hits[].memory_item_id` | string | no | 跳转标识：`GET /memory/items/{id}` |
| `hits[].memory_type` | string | no | §3.2 推荐值 |
| `hits[].title` | string | yes | 标题 |
| `hits[].snippet` | string | yes | 见 Match Semantics |
| `hits[].occurred_at` | string | yes | 真实发生时间 |
| `hits[].source_system` | string | no | 来源系统 |
| `hits[].source_id` | string | no | MemoryItem 层来源对账标识；不能跨层互查（§3.1） |
| `hits[].privacy_class` | string | no | MemoryItem 自身的 privacy_class |
| `hits[].match_type` | string | no | `title` / `content` / `summary` |
| `total` | integer | no | 去重后总命中数（不含分页） |
| `limit` | integer | no | 回显 |
| `offset` | integer | no | 回显 |

### Ordering

`occurred_at DESC NULLS LAST → updated_at DESC → id ASC`，分页稳定性语义与 timeline 一致。

### Empty State / Blank Query

无结果时返回 HTTP 200 空数组。`q` 缺失时为 FastAPI 默认 validation error；`q` 存在但 trim 后为空时返回 HTTP 422：

```json
{ "detail": "Search query must not be blank" }
```

## 6. Memory Item Detail API

### Endpoint

```http
GET /memory/items/{id}
```

返回单条 `MemoryItem` 全字段及其三层追溯链：聚合的 `SourceEvent` 序列与 `RawEvidence` 描述符。

### Response Fields

顶层（MemoryItem 全字段）：

| JSON path | 类型 | nullable |
|---|---|---|
| `id` | string | no |
| `memory_type` | string | no |
| `source_system` | string | no |
| `source_id` | string | no |
| `title` | string | yes |
| `content` | string | yes |
| `summary` | string | yes |
| `topic_ids` | array | no |
| `project_ids` | array | no |
| `importance` | number | yes |
| `privacy_class` | string | no |
| `evidence_cutoff_date` | string | yes |
| `occurred_at` | string | yes |
| `created_at` | string | no |
| `updated_at` | string | no |
| `metadata` | object | no |

`events` 数组（`SourceEventView`）：

| JSON path | 类型 | nullable |
|---|---|---|
| `events[].id` | string | no |
| `events[].kind` | string | no |
| `events[].source_id` | string | no |
| `events[].actor` | string | yes |
| `events[].project` | string | yes |
| `events[].summary` | string | yes |
| `events[].occurred_at` | string | yes |
| `events[].captured_at` | string | no |
| `events[].raw_evidence_ids` | array | no |
| `events[].refs` | array | no |

`evidence` 数组（`RawEvidenceDescriptor`）：

| JSON path | 类型 | nullable |
|---|---|---|
| `evidence[].id` | string | no |
| `evidence[].source_type` | string | no |
| `evidence[].source_id` | string | no |
| `evidence[].captured_at` | string | no |
| `evidence[].occurred_at` | string | yes |
| `evidence[].evidence_cutoff_date` | string | yes |
| `evidence[].raw_format` | string | no |
| `evidence[].is_reference_only` | boolean | no |
| `evidence[].raw_ref` | string | yes |
| `evidence[].size_bytes` | integer | no |
| `evidence[].checksum` | string | no |
| `evidence[].privacy_class` | string | no |

### Ordering 与关联语义

- **`events` 按 `source_event_ids` 数组原序返回**。该顺序是对话回放顺序的唯一权威来源，不按时间重排；消费方不得在客户端按 `occurred_at` 重排（相同或为空的 `occurred_at` 会打乱回放）。
- `evidence` 为 MemoryItem 与全部 events 引用的 `RawEvidence` id 并集去重后的描述符列表，按 `id ASC` 排序。消费方经 `events[].raw_evidence_ids` → `evidence[].id` 自行关联。
- **`raw_body` 不返回**。描述符中的 `checksum` 与 `raw_ref` 已满足追溯链保留要求；原文读取端点为 deferred（见 §11）。

### Not Found

id 不存在时返回 HTTP 404：

```json
{ "detail": "Memory item not found" }
```

## 7. 错误状态契约

| 场景 | PCE 返回 | 消费方处理约定 |
|---|---|---|
| PCE 进程不可达 | 无响应 | 展示服务不可用占位状态，不崩溃 |
| PCE 返回 5xx | HTTP 500，`{ "detail": "Internal server error" }` | 按离线状态处理，不向用户透传 `detail` |
| timeline / search 无结果 | HTTP 200 + 空数组 + `total: 0` | 正常空状态，不得处理为错误 |
| memory item 不存在 | HTTP 404，`{ "detail": "Memory item not found" }` | 业务状态，不应展示为 PCE 离线 |
| `q` trim 后为空 | HTTP 422，`{ "detail": "Search query must not be blank" }` | 提交前客户端校验可避免 |
| query 参数类型/格式非法 | HTTP 422，FastAPI 默认 validation error | 视为客户端 bug 修正调用方 |
| 权限不足 | **不产生**：v0.2 读 API 无认证，无 401/403 | — |

**关于 `privacy_class` 的显式澄清**：`privacy_class` 是查询过滤条件，不是授权控制。不带该过滤参数的请求返回全部档位（含 `sensitive`）的数据。在无认证的本地部署边界内，访问控制由部署方式（仅监听 localhost）承担，不由本契约承担。

## 8. 格式约定

| 类型 | 约定 |
|---|---|
| 时间戳 | ISO 8601 字符串（UTC，带时区偏移），由 FastAPI 序列化 |
| `null` 时间戳 | JSON `null`；消费方不显示时间标注 |
| `null` title / summary | JSON `null`；消费方显示本地占位文案 |
| `content` | 原始字符串；不声明 Markdown 语义，消费方渲染需自行 sanitize |
| `snippet` | 纯文本片段，最多约 200 字符，可能以 `...` 开头或结尾 |
| `match_type` | 字面量 `title` / `content` / `summary` |
| `metadata` | JSON object；内部 key 随导入来源变化，消费方不应依赖未在本文档列出的 key |
| 枚举字段 | 均为开放集合（§3.2），消费方不应硬编码为唯一合法值 |

## 9. Topic Views

自 v0.2 step-6 起生效。Topic 定义为规则式（代码内 `TOPIC_DEFINITIONS` 经 `pce-tag` upsert 进 `topics` 表）；`MemoryItem.topic_ids` 由 `pce-tag` 全量重算写入（权威写入方），写入端点携带的 hint 会被覆盖。

### 9.1 `GET /memory/topics`

全部 topic 及其记忆条目数。

| JSON path | 类型 | nullable | 说明 |
|---|---|---|---|
| `topics` | array | no | — |
| `topics[].id` | string | no | topic 标识 |
| `topics[].name` | string | no | 显示名 |
| `topics[].description` | string | yes | 描述 |
| `topics[].memory_item_count` | integer | no | 按 `MemoryItem.topic_ids` 统计；未标注 topic 计 0 |

排序：`memory_item_count DESC → name ASC`。无 topic 时返回空数组（HTTP 200）。

### 9.2 `GET /memory/topics/{topic_id}/items`

该 topic 下的 MemoryItem 列表。

Query 参数：`limit`（默认 `20`，`1..100`）、`offset`（默认 `0`，`>= 0`）。

| JSON path | 类型 | nullable | 说明 |
|---|---|---|---|
| `items` | array | no | `TopicMemoryItemHit` 列表 |
| `items[].memory_item_id` | string | no | 跳转标识：`GET /memory/items/{id}` |
| `items[].memory_type` | string | no | §3.2 推荐值 |
| `items[].title` | string | yes | 标题 |
| `items[].snippet` | string | yes | `summary` 前 200 字符；`summary` 为 `null` 时为 `null`（不从 content 合成） |
| `items[].occurred_at` | string | yes | 真实发生时间 |
| `items[].source_system` | string | no | 来源系统 |
| `items[].source_id` | string | no | MemoryItem 层来源对账标识 |
| `items[].privacy_class` | string | no | MemoryItem 自身档位 |
| `total` / `limit` / `offset` | integer | no | 与 §5 语义一致 |

`TopicMemoryItemHit` 与 §5 的 `MemoryItemHit` 同源异形：**无 `match_type`**（无命中词语义），`snippet` 语义也不同（summary 截断而非命中上下文）。

排序：`occurred_at DESC NULLS LAST → updated_at DESC → id ASC`（与 §5 一致，分页稳定）。

错误状态：topic 不存在 → HTTP 404，`{ "detail": "Topic not found" }`；无条目 → HTTP 200 空数组 + `total: 0`。

## 10. Deprecated：v0.1 端点

以下端点保留只读运行、不再演进，新消费方不得接入：

| 端点 | 替代 |
|---|---|
| `GET /conversations`、`GET /conversations/{id}` | `GET /memory/timeline` + `GET /memory/items/{id}` |
| `GET /search` | `GET /memory/search` |
| `GET /topics`、`GET /topics/{id}/conversations` | `GET /memory/topics` + `GET /memory/topics/{id}/items`（§9） |

v0.1 端点基于旧三表（`raw_archive_items` / `conversations` / `message_records`）运行，数据截至 v0.1 导入。物理移除 **blocked**：挂 v0.1 三表 backup 窗口决策（v0.2 OVERVIEW §6 open question，v0.3 OVERVIEW 起草时确认）。

原 `console-api-contract.md` 已归档至 `docs/archived/console-api-contract.md`。

## 11. 不在本契约内

- 写入端点（`WRITE_CONTRACT.md` 及 step-5）
- RawEvidence 原文读取（`raw_body` / 磁盘引用解引用）——deferred，触发条件见 `docs/TODO.md`
- 搜索结果事件级锚点（not doing，v0.2 内；见 step-4 §9）
- 认证、授权与远程访问控制
- Console 前端实现细节
- 全文检索 / 语义检索

## 12. 变更历史

| 版本 | 日期 | 变更摘要 |
|---|---|---|
| v0.2 | 2026-07-12 | 初始版本：timeline / memory search / memory item detail 三类只读 API；取代 console-api-contract.md |
| v0.2 | 2026-07-20 | step-6：§9 Topic Views 从占位转正（`GET /memory/topics` / `GET /memory/topics/{id}/items`）；§10 替代端点指向新路径 |
