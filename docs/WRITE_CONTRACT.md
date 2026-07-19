# PCE 写入契约

> 协议版本：v0（2026-07-19，随 v0.2 step-5 落地，取代占位骨架）
>
> 本协议遵循 workspace `docs/PROTOCOLS.md` §二（公共语义）和 §三（版本演进规则），使用以下公共类型：
> `privacy_class` / `consent_scope` / `raw_format` / `is_reference_only` / `checksum` / `conversation_kind` / `TEXT_THRESHOLD`
>
> 字段语义、枚举值域以 workspace `docs/PROTOCOLS.md` §二 为准，本文档不复述定义。

## 1. 定位

本契约定义外部生产方向 PCE 写入语义记忆事件的标准接口。客户端应能凭本文档独立实现，无需阅读 PCE 后端代码。

- **消费方**：PCE（personal-context-engine）。
- **生产方（v0.2 active）**：DID（`reading_signal`）、Console Tasks（`work_journal_event`）。
- **与读契约的边界**：只读 API 见 `memory-api-contract.md`；读 API 无认证，写 API 走本契约 token 机制。
- **版本演进规则**：v0 落地后在 v0.2 版本周期内不做不兼容变更；新字段一律可选；破坏性变更等下一个版本。

## 2. 连接信息

- 服务默认 bind `127.0.0.1`（`PCE_WRITE_BIND_HOST` 可配，但 v0.2 严格 local-only，写入端点对非 loopback 来源返回 `403`）。
- Token 配置：环境变量 `PCE_WRITE_TOKEN`（或 backend `.env`）。未配置时所有写入请求返回 `503`。
- 请求携带 `Authorization: Bearer <token>` 头。
- Kill switch：`PCE_WRITE_ENDPOINTS_ENABLED=false` 可整体关闭写入端点（`503`）。
- 浏览器侧调用受 CORS 限制，详见 §6。

## 3. 通用约定

- 时间戳字段（`occurred_at` / `evidence_cutoff_date`）为 ISO 8601 字符串，建议带时区；`occurred_at` 是源头真实发生时间，`evidence_cutoff_date` 是生产方产出该事件快照的时间轴锚点，两者不互相回填。
- `metadata` 为自由 JSON object，key 由生产方自定；PCE 原样保存到 `RawEvidence.metadata`（`SourceEvent.metadata` 会额外合并 `signal_type` / `event_type`）。
- `raw_payload` 编码：`raw_payload_encoding = "utf8"`（默认，原文文本）或 `"base64"`。`raw_format = "binary_ref"` 时必须用 `base64`，否则 `422`。
- **`TEXT_THRESHOLD` = 64 KB（UTF-8 encoded bytes，已锁定；`PROTOCOLS.md` 同步）**。文本格式且 payload ≤ 64 KB → 主库内联 `raw_body`；超限或 `binary_ref` → 落盘 `data/raw_ref/<source_system>/<sha256[:2]>/<sha256>.<ext>`，主库存 `raw_ref`（引用优先规则沿用 `PROTOCOLS.md` §二 三件套）。
- 请求体上限：`PCE_WRITE_MAX_BODY_BYTES`（默认 16 MB），按 `Content-Length` 判定，超限 `413`。

### 3.1 通用请求字段（两类事件共享）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source_system` | string | 是 | 见各端点允许值；importer 平台（`gemini_web`/`chatgpt`/`claude`）不允许，`422` |
| `source_id` | string | 是 | 生产方保证全局唯一且稳定；PCE 不做派生 |
| `occurred_at` | datetime\|null | 否 | 事件真实发生时间 |
| `evidence_cutoff_date` | datetime\|null | 否 | 快照时间锚点；幂等语义见 §9 |
| `privacy_class` | enum | 否 | `public`/`personal`/`sensitive`/`secret`，默认 `personal` |
| `consent_scope` | string\|null | 否 | 语义见 `PROTOCOLS.md` |
| `actor` | string\|null | 否 | 事件主体（如 user id） |
| `project` | string\|null | 否 | 关联项目标识 |
| `metadata` | object | 否 | 自由 key |
| `raw_payload` | string | 是 | 原始 payload（原文或 base64） |
| `raw_format` | enum | 是 | `json`/`markdown`/`html`/`text`/`binary_ref` |
| `raw_payload_encoding` | enum | 否 | `utf8`（默认）/`base64` |
| `entities` | array\<object\> | 否 | 原样存 `SourceEvent.entities` |
| `refs` | array\<object\> | 否 | 原样存 `SourceEvent.refs`（不回填 MemoryItem） |
| `title` / `summary` / `content` | string\|null | 否 | MemoryItem 派生字段 |
| `importance` | number\|null | 否 | [0, 1] |
| `topic_ids` / `project_ids` | array\<string\> | 否 | hint；仅首次 insert 落库，更新不覆盖；step-6 前不被消费 |

## 4. POST /write/reading_signal

DID 写入 reading 事件。

专有字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source_system` | enum | 否 | `did`（默认）/`console_tasks`/`pce` |
| `signal_type` | enum | 是 | `exposure`/`read`/`skip`/`save`/`feedback`；服务端写入 `SourceEvent.metadata.signal_type` |

落库语义：`RawEvidence.source_type = "did_event"`；`SourceEvent.kind = "reading_signal"`；`MemoryItem.memory_type = "reading_signal"`。期望的 `actor` = user id；`refs` 建议含 `source_url` / `document_id` 引用对象。

示例：

```bash
curl -s -X POST http://127.0.0.1:8000/write/reading_signal \
  -H "Authorization: Bearer $PCE_WRITE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "source_system": "did",
    "source_id": "did:signal:2026-07-19:article-42:read",
    "occurred_at": "2026-07-19T08:00:00+00:00",
    "evidence_cutoff_date": "2026-07-19T09:00:00+00:00",
    "signal_type": "read",
    "raw_payload": "{\"url\": \"https://example.com/article\"}",
    "raw_format": "json",
    "title": "read: example article",
    "refs": [{"type": "source_url", "href": "https://example.com/article"}]
  }'
```

成功响应（`200`，`IngestAck`）：

```json
{
  "raw_evidence_id": "…uuid…",
  "source_event_id": "…uuid…",
  "memory_item_id": "…uuid…",
  "raw_evidence_status": "created",
  "source_event_status": "created",
  "memory_item_status": "created"
}
```

`*_status` 取值：`raw_evidence_status` ∈ `created`/`reused_same_cutoff`；`source_event_status` / `memory_item_status` ∈ `created`/`updated`。

## 5. POST /write/work_journal_event

Console Tasks 写入 semantic work event。

专有字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source_system` | enum | 否 | `console_tasks`（默认）/`pce` |
| `event_type` | string | 是 | 非空自由字符串（如 `task_created` / `proposal_accepted` / `artifact_referenced`），无白名单；服务端写入 `SourceEvent.metadata.event_type` |

落库语义：`RawEvidence.source_type = "task_event"`；`SourceEvent.kind = "work_journal_event"`；`MemoryItem.memory_type = "work_journal"`。task / proposal / artifact 引用放 `refs`，原样保留在 `SourceEvent.refs`。

请求 / 响应形态与 §4 相同（`signal_type` 换 `event_type`）。

## 6. 调用上下文与 CORS 约束

PCE 的 CORS 配置 `allow_methods` 仅含 `GET`：写入端点对浏览器侧 `fetch` 的预检请求一律拒绝。这是有意为之的访问面约束（明文 token 落浏览器 JS 即等同泄露）。

允许的客户端形态：

- 本地服务进程（DID 的 Python / Java / Node 客户端，`httpx` / `requests` / `reqwest` 等直接 POST，不经预检）。
- Console（Tauri）的 **Rust side** HTTP 通道；Console 项目自行保证写 PCE 的路径不从 webview JS 发起。
- CLI / 服务端代码（手动测试与运维）。

禁止：浏览器 JS / Console webview `fetch` 直调。若未来确有需求，在 v0.3+ 扩 CORS 时一并评估 token 暴露风险。

## 7. GET /write/_health

探活端点。**不要求 token、不要求 loopback**（便于远程探活）。返回：

```json
{"enabled": true}
```

`enabled` = token 已配置且 kill switch 未关闭。另外 `GET /healthz` 响应含 `write_enabled` 字段，语义相同。

## 8. 错误状态契约

| HTTP | detail | 触发 |
|---|---|---|
| 200 | `IngestAck` | upsert 完成 |
| 401 | `"invalid or missing write token"` | `Authorization` 头缺失、无 `Bearer ` 前缀或 token 错值 |
| 403 | `"write endpoints are local-only"` | 非 loopback（`127.0.0.1`/`::1`）来源 |
| 409 | `"partial-unique conflict on (source_system, source_id, evidence_cutoff_date)"` | 极端并发 race；客户端可重试 |
| 413 | `"request body exceeds <N> bytes"` | `Content-Length` 超过 `PCE_WRITE_MAX_BODY_BYTES` |
| 422 | FastAPI 默认 Pydantic 校验错误结构 | 字段缺失、`Literal` 不匹配、类型错、`privacy_class` 非法、`binary_ref` 与 `utf8` 互斥、base64 无效、**请求体非合法 JSON**（`json_invalid`） |
| 500 | `"internal database error"` | 非 partial-unique 的数据库完整性错误 |
| 503 | `"write endpoints disabled: PCE_WRITE_TOKEN is not configured"` / `"write endpoints disabled"` | token 未配置 / kill switch 关闭 |

约定：

- 客户端按 `detail` 是数组即视为字段级校验错（`{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}`）。
- 请求体非合法 JSON 同样归入 `422`（FastAPI 默认 `json_invalid` 通道）；本契约**不使用 `400`**。
- auth 检查顺序固定：local-only（403）→ 启用状态（503）→ token（401）。
- `source_system` 传 `gemini_web` / `chatgpt` / `claude` 会被 `Literal` 校验以 `422` 拒绝：ai_conversation 类数据必须走 `pce-import` CLI，不经写入端点。

## 9. 幂等语义

- 三层共同幂等 key 为 `(source_system, source_id)`；`RawEvidence` 唯一性主轴为 `(source_system, source_id, evidence_cutoff_date)`（NULL cutoff 单独一档）。
- 同 `(source_system, source_id, evidence_cutoff_date)` 重发：`raw_evidence_status = "reused_same_cutoff"`，`SourceEvent` / `MemoryItem` 刷新为最新入参（`updated`），行数不变——重发实质是 no-op + 字段刷新。
- 不同 `evidence_cutoff_date`：`RawEvidence` 累积快照（每 cutoff 一条）；`SourceEvent.raw_evidence_ids` / `MemoryItem.raw_evidence_ids` 顺序保持地追加新快照 id；`MemoryItem.evidence_cutoff_date` 取历史最大值（NULL 视为最小）。
- `MemoryItem.source_event_ids` 顺序与写入顺序一致，去重合并在应用层完成。
- `topic_ids` / `project_ids` hint 仅在 MemoryItem 首次 insert 时落库；后续重发不覆盖既有值。

## 10. 未来生产方（v0.3+ planned，不在 v0 范围）

- **Lazy Pet**：episode 摘要、记忆文件快照引用、偏好变化、工作流日志事件。schema 待定。
- **ANHS**：创作决策。schema 待定。

接入时机与 schema 由对应版本的 OVERVIEW 决定；本契约 v0 不预留字段。

## 11. 不在本契约内

- importer CLI（`pce-import`，服务 `gemini_web` / `chatgpt` / `claude` 三平台）。
- 只读 API（见 `memory-api-contract.md`）。
- 远程访问（非 loopback）、token 轮换、多用户认证、多 tenant 隔离、速率限制（v0.3+ 远程化时评估）。
- `agent_tool` 类 raw 与 chunk 分类器（v0.2 整版本 Non-Goal）。
- `privacy_class = secret` 的特殊直写规则（v0.3+；v0 按普通值接受）。
- 写入审计专表（v0 仅依赖 `RawEvidence.metadata` 保留请求来源信息）。

## 12. 变更历史

- **v0**（2026-07-19）：初版，取代占位骨架。定义 `reading_signal` / `work_journal_event` 两类事件、local-only token 机制、错误状态契约与幂等语义。生产方收紧为 DID + Console Tasks（active），Lazy Pet / ANHS 移入未来生产方。
