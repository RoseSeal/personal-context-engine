---
step: step-5
title: WRITE_CONTRACT v0 与本地写入端点
version: v0.2
status: completed
last_updated: 2026-07-19
derives_from: ./OVERVIEW.md#step-5--write_contract-v0-与本地写入端点
---

> 执行状态：completed（2026-07-19）。Phase A–E 全部落地：`WRITE_CONTRACT.md` v0 正式契约、
> `/write/reading_signal` / `/write/work_journal_event` / `/write/_health` 三端点、
> local-only token 机制、413 body 上限、`healthz.write_enabled`。
> 全量 212 passed / 11 skipped + 真实服务 curl smoke（创建 / 幂等重放 / 401 / 422）。

# step-5 — `WRITE_CONTRACT v0` 与本地写入端点

## 1. Step Anchor

锁定自 `docs/v0.2/OVERVIEW.md` 的 step-5 条目，原文不复述。

- **Objective:** 落地 DID / Console Tasks 提交事件的写入端点；起草 `WRITE_CONTRACT.md`；引入 local-only token 作为写入端点的最低访问保护。
- **DoD anchors:**
  1. 客户端提交 `source_system` + `source_id`，PCE 按 `(source_system, source_id)` upsert。
  2. 写入端点校验 local-only token；只读 GET API 保持无认证。
  3. `WRITE_CONTRACT.md` 列出两类事件 schema、必填字段、错误状态、幂等语义。
  4. 缺失 token / 缺失字段 / `privacy_class` 不合法等错误状态有明确响应码与 `detail`。
- **Scope ceiling:** 不实现真实 DID / Console Tasks 客户端集成；不做 token 轮换、多用户认证或多 tenant 隔离。

## 2. Current State

step-1 / step-2 已落地：

- `RawEvidence` / `SourceEvent` / `MemoryItem` 模型与三表 schema；`(source_system, source_id)` partial unique 已在位。
- `app/db/legacy_guard.py` 阻拦 v0.1 表写入。
- step-3 计划中引入的 `app/ingest/v02_writer.py::write_three_layers` 是写入端点的天然底层。

当前不存在的：

- 任何 PCE 写入 HTTP 端点；现有 `app/api/*.py` 全为只读。
- 任何认证 / 鉴权机制；`Settings` 内无 token 字段。
- `docs/WRITE_CONTRACT.md`（文件不存在）。

## 3. Scope Classification

| 项 | 分类 | 触发条件 / 下一处理点 |
|---|---|---|
| 真实 DID / Console Tasks 客户端集成 | not doing | 各自项目自行接入；PCE 仅提供契约与端点 |
| Token 轮换 / 多用户认证 / 多 tenant | not doing | v0.3+ 远程访问开启时考虑 |
| 远程访问（非 localhost） | not doing | v0.2 严格 local-only；端点默认 bind 127.0.0.1 |
| 速率限制 / 限流 | not doing | local-only 下风险低；远程化时再加 |
| 写入端点对 ai_conversation 类 source_event 开放 | not doing | importer 走 CLI；写入端点仅服务 DID / Console Tasks 两类 kind |
| Memory search / timeline API | deferred | step-4 |
| 同步推送通知（webhook 回调） | deferred | v0.3+ |
| 写入审计日志（专表） | deferred | v0.3+；本步骤仅依赖 `RawEvidence.metadata` 保留请求来源信息 |

## 4. Design Decisions

### 4.1 Local-only token 机制

新增配置字段 `Settings.write_token: SecretStr | None`（来自 env `PCE_WRITE_TOKEN`）。

行为：

- 启动时检查：若 `write_token is None` 且**任何写入端点已挂载**，FastAPI startup hook 打印 warning 并将端点状态切换为"未配置"——所有写入请求一律返回 `503 Service Unavailable`，`detail = "write endpoints disabled: PCE_WRITE_TOKEN is not configured"`。这样默认安装不会意外开放写入。
- 当 `write_token` 已配置：请求必须携带 `Authorization: Bearer <token>` 头，且明文等值匹配。比较使用 `secrets.compare_digest` 防时序侧信道。
- 不匹配 → `401 Unauthorized`，`detail = "invalid or missing write token"`。
- 端点默认仅响应 `127.0.0.1` / `::1` 来源；通过 `Settings.write_bind_host: str = "127.0.0.1"` 控制（启动期由 uvicorn 命令行或 settings 注入；本步骤不引入 reverse proxy 适配）。
- 远程访问场景（非 loopback） → 端点中间件返回 `403 Forbidden`，`detail = "write endpoints are local-only"`。

实现要点：

- 中间件 `app/api/auth.py::WriteTokenAuth`，FastAPI dependency 形式：

```python
def require_write_token(
    request: Request,
    authorization: str | None = Header(None),
) -> None: ...
```

- 该 dependency 包含三步检查：local-only host → 端点启用状态 → token 比较；任一失败抛 `HTTPException` 与对应状态码。

### 4.2 写入端点结构

新增路由前缀 `/write`，挂载于 `app/api/write.py`：

| 端点 | 方法 | 目的 |
|---|---|---|
| `POST /write/reading_signal` | DID 写入 reading 事件 |
| `POST /write/work_journal_event` | Console Tasks 写入 semantic work event |
| `GET /write/_health` | 探活；返回 `{"enabled": bool}`；**不要求 token**（用于客户端发现写入是否启用） |

所有写端点接受 `Content-Type: application/json`；返回 `application/json`。

通用错误码（对齐 FastAPI 默认 + 业务扩展）：

| HTTP | detail | 触发 |
|---|---|---|
| 200 | 正常响应 | upsert 完成 |
| 400 | `"malformed json body"` | 请求体非合法 JSON（FastAPI 解析阶段失败） |
| 401 | `"invalid or missing write token"` | token 错或缺 |
| 403 | `"write endpoints are local-only"` | 非 loopback 来源 |
| 409 | `"partial-unique conflict on (source_system, source_id, evidence_cutoff_date)"` | 极端 race；客户端可重试或调查 |
| 413 | `"request body exceeds <N> bytes"` | body 超过 `Settings.write_max_body_bytes`（默认 16MB）；由 ASGI 层中间件返回 |
| 422 | FastAPI 默认 Pydantic 校验错误结构 | 字段缺失、`Literal` 不匹配、类型错、业务约束如 `privacy_class` 不在枚举、`raw_format=binary_ref` 与 `raw_payload_encoding=utf8` 互斥等 |
| 503 | `"write endpoints disabled: PCE_WRITE_TOKEN is not configured"` | token 未设置 |

关键约束：

- **不引入自定义 `RequestValidationError` handler**。FastAPI 默认把 Pydantic 校验失败映射为 `422`，结构是 `{"detail": [{"loc": [...], "msg": "...", "type": "..."}, ...]}`。本契约接受该默认结构，客户端按 `detail` 是数组即视为字段级校验错。这样避免 400 与 422 的边界不清。
- `400` 仅留给 JSON 解析失败（请求体根本不是合法 JSON），由 FastAPI 默认在 Pydantic 之前抛出。
- `413` 在 `app/main.py` 加 starlette middleware 实现：超过 `write_max_body_bytes` 直接返回；`WRITE_CONTRACT.md` §3 文档化该上限。
- `409` 仅在 `write_three_layers` 因 partial-unique 冲突且 SELECT 复用判断失败时触发；正常 upsert 不应到 `409`。
- 业务字段级互斥（如 `binary_ref` 与 `utf8` 编码不一致）由 Pydantic `model_validator` 在 schema 层校验，自然归入 `422` 默认通道，不再单列。

### 4.3 通用请求 / 响应 schema

新增 `app/schemas/write.py`：

```python
class IngestEventBase(BaseModel):
    source_system: str = Field(..., min_length=1)
    source_id: str = Field(..., min_length=1)
    occurred_at: datetime | None = None
    evidence_cutoff_date: datetime | None = None
    privacy_class: Literal["public", "personal", "sensitive", "secret"] = "personal"
    consent_scope: str | None = None
    actor: str | None = None
    project: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    raw_payload: str           # base64 或原文文本，看 raw_format
    raw_format: Literal["json", "markdown", "html", "text", "binary_ref"]
    raw_payload_encoding: Literal["utf8", "base64"] = "utf8"
    # 客户端可附带服务端原样存进 SourceEvent.entities / refs
    entities: list[dict[str, Any]] = Field(default_factory=list)
    refs: list[dict[str, Any]] = Field(default_factory=list)
    # MemoryItem 派生
    title: str | None = None
    summary: str | None = None
    content: str | None = None
    importance: float | None = Field(None, ge=0, le=1)
    topic_ids: list[str] = Field(default_factory=list)
    project_ids: list[str] = Field(default_factory=list)

class IngestAck(BaseModel):
    raw_evidence_id: str
    source_event_id: str
    memory_item_id: str
    raw_evidence_status: Literal["created", "reused_same_cutoff"]
    source_event_status: Literal["created", "updated"]
    memory_item_status: Literal["created", "updated"]
```

子类：

```python
class ReadingSignalIngestRequest(IngestEventBase):
    source_system: Literal["did", "console_tasks", "pce"] = "did"
    # reading_signal 期望的 actor / refs 形态：actor=user_id; refs 含 source_url / document_id
    signal_type: Literal["exposure", "read", "skip", "save", "feedback"]
    # 服务端在 SourceEvent.metadata.signal_type 写入

class WorkJournalEventIngestRequest(IngestEventBase):
    source_system: Literal["console_tasks", "pce"] = "console_tasks"
    event_type: str = Field(..., min_length=1)  # e.g. "task_created" / "proposal_accepted" / "artifact_referenced"
```

`raw_payload` 处理：

- `raw_payload_encoding == "utf8"`：`raw_payload.encode("utf-8")`；要求 `raw_format` 是文本类（非 `binary_ref`）。
- `raw_payload_encoding == "base64"`：`base64.b64decode(raw_payload)`；任何 `raw_format` 都允许，但通常用于 `binary_ref` 或大文件场景。

校验：`raw_format == "binary_ref"` 且 `raw_payload_encoding == "utf8"` → 422，`detail = "binary_ref payload must be base64-encoded"`。

### 4.4 端点处理流程

`POST /write/reading_signal` 处理（`work_journal_event` 等价）：

1. 经 `require_write_token` 校验通过。
2. Pydantic 解析请求体；失败 → 400。
3. 解码 `raw_payload` → bytes。
4. 构造 spec：
   - `RawEvidenceSpec`：`source_type` 由端点决定（`reading_signal` → `"did_event"`，`work_journal_event` → `"task_event"`）；`conversation_kind = None`；其余字段由请求体 + bytes 决定。
   - `SourceEventSpec`：单条；`kind` 由端点决定（`"reading_signal"` / `"work_journal_event"`）；`source_id` 直接复用请求体（写入端点不做 source_id 派生，客户端负责保证唯一）；`metadata` 合并请求 metadata + `{"signal_type": ...}` 或 `{"event_type": ...}`。
   - `MemoryItemSpec`：`memory_type` 由端点决定（`reading_signal` → `"reading_signal"`；`work_journal_event` → `"work_journal"`）；`title` / `content` / `summary` 由请求体决定（缺省为 `None`）。
5. 调用 `v02_writer.write_three_layers`（step-3 §4.1 抽出的共享函数）；该函数返回 `WriteResult`，已包含三层 ids 与 created/updated 状态。
6. 把 `WriteResult` 字段直接映射为 `IngestAck`：
   - `IngestAck.raw_evidence_id = WriteResult.raw_evidence_id`
   - `IngestAck.raw_evidence_status = WriteResult.raw_evidence_status`
   - `IngestAck.source_event_id = WriteResult.source_event_ids[0]`（写端点每次单 event）
   - `IngestAck.source_event_status = WriteResult.source_event_statuses[0]`
   - `IngestAck.memory_item_id = WriteResult.memory_item_id`
   - `IngestAck.memory_item_status = WriteResult.memory_item_status`
7. 返回 HTTP 200。

`source_event_status` / `memory_item_status` 的 created/updated 判定由 `write_three_layers` 内部完成（pre-upsert SELECT + upsert）；写端点不再单独查存在性，避免双重往返。

错误事务处理：任何异常 → session rollback；底层数据库 `IntegrityError` 因 partial unique 冲突 → 转 409；其他 `IntegrityError` 透传 500 但 `detail` 仅 `"internal database error"`。

### 4.5 `WRITE_CONTRACT.md` 重写

`docs/WRITE_CONTRACT.md` **已存在**为占位骨架（标题、定位、引用优先规则提示、"待起草内容"清单），且授权生产方列出 DID / Lazy Pet / ANHS / Console Tasks 四方，引用根级 `PROTOCOLS.md` 作为公共语义来源。本步骤**重写**该文件为 v0 正式契约，不另建新文件。

重写规则：

- **生产方列表收紧到 v0.2 范围**：DID 与 Console Tasks 列为 active producer；Lazy Pet 与 ANHS 在 v0.2 不接入（OVERVIEW Non-Goals 显式），移入"未来生产方"子节，标注"v0.3+ 接入；schema 待定，不在 v0 范围"。删除会让原有生产方计划丢失上下文；保留但明确分层是正确做法。
- **保留对 `PROTOCOLS.md` 的引用**：`privacy_class` / `consent_scope` / `raw_format` / `is_reference_only` / `checksum` / `conversation_kind` / `TEXT_THRESHOLD` 等公共类型沿用根级语义，不在本文件复述定义。
- **锁定 `TEXT_THRESHOLD = 64KB`**：占位文件原本写"v0.2 采样后锁定"，本步骤兑现该锁定（step-1 已经按 64KB UTF-8 bytes 落代码）；在本文件 §3 写明该值，并标 `PROTOCOLS.md` 同步建议。
- **删除"待起草内容"小节**，由下表正式章节替换：

| 章节 | 内容 |
|---|---|
| 1. 定位 | 写入契约目的；消费方 PCE；生产方分层（v0.2 active / v0.3+ planned）；与读契约的边界；版本演进规则 |
| 2. 连接信息 | bind host 默认 `127.0.0.1`；token 配置（`PCE_WRITE_TOKEN` env）；浏览器侧调用受 CORS 限制，详见 §6 |
| 3. 通用约定 | 时间戳、字段、metadata 自由 key 规则、`raw_payload` 编码、`TEXT_THRESHOLD = 64KB`、引用优先规则（沿用 `PROTOCOLS.md §二`） |
| 4. POST /write/reading_signal | endpoint、request schema、字段表、成功 / 错误响应、示例 |
| 5. POST /write/work_journal_event | 同上 |
| 6. 调用上下文与 CORS 约束 | 写入端点 `allow_methods` 不包含 POST；浏览器侧 fetch 会被预检拒绝。客户端必须从 Tauri Rust / native HTTP client / 服务端进程发起调用；不支持浏览器 JS 直调。详见 §9 |
| 7. GET /write/_health | 探活；不携带 token；返回 `{"enabled": bool}` |
| 8. 错误状态契约 | 表格汇总 §4.2 错误码（包含 422 / 401 / 403 / 413 / 503 等） |
| 9. 幂等语义 | 同 `(source_system, source_id)` upsert 规则；同 cutoff 重发为 no-op；不同 cutoff 累积 `RawEvidence` 快照；`source_event_ids` / `raw_evidence_ids` 顺序保持 |
| 10. 未来生产方 | Lazy Pet / ANHS 计划接入版本与 schema 待定，不在 v0 范围 |
| 11. 不在本契约内 | importer CLI（走 `pce-import`）、读 API、远程访问、token 轮换、`agent_tool` 类 raw、`privacy_class=secret` 直写规则（v0.3+） |
| 12. 变更历史 | v0 — 2026-05 初版（取代占位骨架） |

文档语义对齐：DID / Console Tasks 客户端必须能从该文档独立实现客户端，无需阅读 PCE 后端代码。

### 4.6 Settings 与启动期变更

`app/core/config.py`：

```python
class Settings(BaseSettings):
    ...
    write_token: SecretStr | None = None
    write_bind_host: str = "127.0.0.1"
    write_endpoints_enabled: bool = True  # 显式 kill switch
```

`app/main.py`：

- 启动 hook 判定 `write_token` 与 `write_endpoints_enabled` 状态，记入 logger（INFO 级别）。
- 写入路由通过 `include_router(write.router)` 挂载；token 校验由 dependency 注入到 router 级别，避免每个端点重复声明。
- Health endpoint `GET /write/_health` 不挂依赖。

不修改：

- 现有读端点路由（不挂 token）。
- **CORS 配置仍维持 `allow_methods=["GET"]`**，写入端点对浏览器侧 fetch 的预检请求一律返回拒绝。这是有意为之的访问面约束：
  - DID 部署形态为本地服务进程（非浏览器），用 `httpx` / `requests` / `reqwest` 等 HTTP client 直接 POST，不经预检。
  - Console Tasks 在 Console（Tauri）项目内运行；其写 PCE 的代码路径必须由 Tauri Rust side 发起（已有 `tauri::api::http` 或 reqwest 通道），**不允许**从 webview JS 直 fetch。Console 项目自行保证此分层。
  - 若未来确有浏览器 JS 直调需求，在 v0.3+ 扩 CORS 时一并评估 token 暴露风险（明文 token 落 JS 即等同泄露），当前版本拒绝该路径。
- WRITE_CONTRACT.md §6 文档化该调用上下文约束，并显式列举允许 / 禁止的客户端形态。

## 5. File & Module Impact

新建：

- `backend/app/api/write.py`
- `backend/app/api/auth.py`
- `backend/app/schemas/write.py`
- `backend/tests/api/test_write_auth.py`
- `backend/tests/api/test_write_reading_signal.py`
- `backend/tests/api/test_write_work_journal_event.py`
- `backend/tests/api/test_write_health.py`

修改：

- `docs/WRITE_CONTRACT.md` — 从占位骨架**重写**为 v0 正式契约；详见 §4.5。保留对 `PROTOCOLS.md` 的引用；生产方列表分层为 v0.2 active（DID / Console Tasks）与 v0.3+ planned（Lazy Pet / ANHS）。
- `backend/app/core/config.py` — 新增 `write_token` / `write_bind_host` / `write_endpoints_enabled` / `write_max_body_bytes`（默认 16MB）。
- `backend/app/main.py` — 挂载 `write.router`；启动日志；加 starlette body-size middleware 实现 413。
- `backend/app/ingest/v02_writer.py`（step-3 产出）— 若 step-3 未先合入，本步骤需先实现 `write_three_layers`；若已合入，直接 import 使用。
- `backend/app/ingest/enums.py` — `RECOMMENDED_SOURCE_EVENT_KINDS` 已含 `reading_signal` / `work_journal_event`，无需改动；`RECOMMENDED_SOURCE_TYPES` 确认含 `did_event` / `task_event`（step-1 已登记）。
- `backend/pyproject.toml` — 无需变更（无新依赖；`secrets` 与 base64 在标准库）。
- 仓库根 `.env.example`（若不存在则新建）— 列出 `PCE_WRITE_TOKEN` 配置示例。

不动：

- step-1 schema 与 step-2 / step-3 importer。

## 6. Test Plan

### 6.1 Auth dependency

`test_write_auth.py`，覆盖三层检查：

- 非 loopback 来源（伪造 `X-Forwarded-For` 等无效；用 `TestClient` 替换 `request.client.host` mock）→ 403。
- `PCE_WRITE_TOKEN` 未配置 → 503（任何端点）。
- token 已配置 + 请求无 `Authorization` 头 → 401。
- 已配置 + `Authorization` 头格式错（无 `Bearer `）→ 401。
- 已配置 + token 错值 → 401；使用 `secrets.compare_digest` 验证（mock 替换确认调用）。
- 已配置 + 正确 token → 通过；继续端点逻辑。
- `GET /write/_health` 在所有 auth 状态下均返回 200，body 反映 `enabled` 状态。

### 6.2 Reading signal

`test_write_reading_signal.py`：

- 合法请求 → 200；`IngestAck` 字段齐全；DB 三表各 1 条；`SourceEvent.kind == "reading_signal"`；`MemoryItem.memory_type == "reading_signal"`。
- 重复请求（同 `source_system` + `source_id` + `evidence_cutoff_date`）→ `raw_evidence_status == "reused_same_cutoff"`；`source_event_status == "updated"`；`memory_item_status == "updated"`；DB 行数不变。
- 不同 `evidence_cutoff_date` → `raw_evidence_status == "created"`；`RawEvidence` 行数 +1；`SourceEvent.raw_evidence_ids` 累积。
- 缺失 `signal_type` → 422（FastAPI 默认 Pydantic 校验响应）；`detail` 数组中含 `loc` 包含 `signal_type`。
- `raw_format == "binary_ref"` 且 `raw_payload_encoding == "utf8"` → 422；`detail` 中含 `binary_ref` 互斥说明（由 Pydantic `model_validator` 抛出）。
- `privacy_class == "x"` → 422；`detail` 中 `loc` 含 `privacy_class`，`type == "literal_error"`。
- 请求体非合法 JSON（如 `b"{"`）→ 400，`detail == "malformed json body"`（或 FastAPI 默认 JSON 解析错误结构；测试断言状态码即可）。
- body 超过 `write_max_body_bytes` → 413。
- 大 payload（> 64KB，`raw_payload_encoding == "base64"`）→ 落盘 `data/raw_ref/did/...`；`RawEvidence.raw_body is None`。

### 6.3 Work journal event

`test_write_work_journal_event.py`：

- 类似 §6.2，事件维度。
- `event_type` 自由字符串；缺失或空 → 400。
- `refs` 含 task / proposal / artifact 引用对象时，原样保留到 `SourceEvent.refs` 与 `MemoryItem.metadata.refs`（如果端点选择回填，由 §4.4 决定；这里实现：默认不回填到 memory_item，只入 source_event.refs）。

### 6.4 Health endpoint

`test_write_health.py`：

- token 未配置 → `{"enabled": false}`。
- token 已配置 + endpoints_enabled = false → `{"enabled": false}`。
- 全部 ok → `{"enabled": true}`。
- 该端点不要求 token；不要求 loopback host（便于远程探活）。

### 6.5 Contract 文档与端点一致性

`test_write_contract_doc.py`：

- 加载重写后的 `docs/WRITE_CONTRACT.md`；对每个声称的端点 + 字段，断言 FastAPI 实际 OpenAPI schema 中存在对应路由 / 字段。
- 验证 `TEXT_THRESHOLD` 在文档中锁定为 64KB，与 step-1 `app/storage/raw_ref.py::TEXT_THRESHOLD_BYTES` 一致。
- 验证生产方列表分层：v0.2 active 必含 DID + Console Tasks；v0.3+ planned 段必含 Lazy Pet + ANHS。
- 验证 `allow_methods` 在 `app.main` 中仍只含 `GET`（防止本步骤实施期误改 CORS）。
- 形态学校验，避免文档与代码漂移。

## 7. Phased Execution

1. **Phase A — Settings + Auth dependency**：`config.py` 字段；`auth.py` + §6.1 测试。
2. **Phase B — write 路由骨架 + health**：空端点 + `_health`；挂载与启动日志；§6.4 测试。
3. **Phase C — reading_signal 端点**：完整 schema + 处理流程；§6.2 测试。
4. **Phase D — work_journal_event 端点**：复用 Phase C 模式；§6.3 测试。
5. **Phase E — `WRITE_CONTRACT.md` 重写**：把现有占位骨架替换为 v0 正式契约（§4.5）；§6.5 一致性测试。

Phase A 是其余 phase 前置；C / D 完成后再起草文档（避免文档基于不稳定 schema）。

## 8. Constraints & Invariants

- 写入端点**绝不**接收 ai_conversation 类 raw（即 source_type `ai_conversation`）；importer 走 CLI。请求体若 source_system 是 `gemini_web` / `chatgpt` / `claude` → 422，`detail = "ai_conversation sources must be imported via pce-import, not write endpoints"`。
- 写入端点不写 `topic_ids` 的实际 topic 标注；客户端可携带 hint，PCE 写入字段但 step-6 之前不被使用。
- Token 比较必须用 `secrets.compare_digest`；用 `==` 提交不通过 code review。
- 端点处理中**不调用 LLM 也不读 raw_body 之外的内容**（local-first 原则）。
- `WRITE_CONTRACT.md` 在 v0.2 落地后不在版本内做不兼容变更；新字段一律可选，破坏性变更等下一个版本。

## 9. Protocol & API Impact

- 新增 HTTP 表面：`POST /write/reading_signal` / `POST /write/work_journal_event` / `GET /write/_health`。
- 现有 `/conversations` 等读端点不动。
- **客户端调用上下文约束**：CORS 仍只允许 `GET`，写端点对浏览器侧 fetch 不可达。允许的客户端形态：
  - 本地服务进程（DID 的 Python / Java / Node 客户端）。
  - Tauri Rust side / `tauri::api::http` 通道（Console Tasks 在 Console 项目内的写入路径）。
  - CLI / 服务端代码（手动测试与运维）。
  - 禁止：浏览器 JS / Console webview `fetch` / Server-Sent Events 客户端从浏览器侧直调。
- 客户端集成方（DID、Console Tasks）需阅读 `docs/WRITE_CONTRACT.md` §6；本步骤完成后即可对外承诺接口稳定。

## 10. Open Risks

- **Token 配置易遗忘**：用户启动 PCE 时若未设 `PCE_WRITE_TOKEN`，写入端点静默 503。Phase B 在启动日志显式打印 INFO `"write endpoints disabled: PCE_WRITE_TOKEN not set"`，并在 `GET /healthz` 返回体增加 `"write_enabled": bool`（小改动，不破坏现有响应字段）。
- **Local-only 检查的可绕过性**：reverse proxy 后端看到的 `request.client.host` 是 loopback，但实际来自远程。v0.2 默认部署不在 reverse proxy 后；文档显式声明此前提；远程化场景在 v0.3+ 加 mTLS 或更强机制。
- **`compare_digest` 与 SecretStr**：FastAPI 默认 `Header` 解析为 str；`Settings.write_token` 是 `SecretStr`。比较时需 `secrets.compare_digest(token.encode(), settings.write_token.get_secret_value().encode())`；测试覆盖 SecretStr 解包路径。
- **请求体 raw_payload 超大**：HTTP body 默认无上限。在 `app/main.py` 加 starlette middleware 控制（默认 `write_max_body_bytes=16*1024*1024`，由 `Settings` 暴露 env `PCE_WRITE_MAX_BODY_BYTES`）；超过直接返回 413（见 §4.2 错误表）。`WRITE_CONTRACT.md` §3 文档化该上限。
- **`signal_type` / `event_type` 取值未约束**：v0.2 不对 `event_type` 做白名单（OVERVIEW 已开放枚举）。客户端可写入任意字符串；step-4 search API 需要忍受此自由度。

## 11. Step DoD Closure Map

1. `(source_system, source_id)` upsert → §4.4 + §6.2 / §6.3。
2. token 校验 + 只读 GET 无认证 → §4.1 + §6.1。
3. `WRITE_CONTRACT.md` 包含两类事件 schema + 错误状态 + 幂等语义 → §4.5 + §6.5。
4. 错误状态明确响应码 + detail → §4.2 + §6.1 / §6.2 / §6.3。

实际完成状态以 PR / commit 与对应测试通过情况为准。

## 12. Deviations

实现期偏差（2026-07-19，均已在 `WRITE_CONTRACT.md` 中如实文档化，不影响 DoD）：

1. **§4.2 的 `400` 不可实现**：FastAPI ≥ 0.100 将 malformed JSON 归入 `RequestValidationError` → `422`（`json_invalid`），而 §4.2 同时约束"不引入自定义 handler"，两者冲突。取 `422`，契约 §8 声明"本契约不使用 400"。§6.2 测试计划已预留该弹性（"测试断言状态码即可"）。
2. **§8 的 ai_conversation 专用 detail 未实现**：`source_system` 传 `gemini_web` / `chatgpt` / `claude` 由 Pydantic `Literal` 校验以 `422`（`literal_error`，`loc` 含 `source_system`）拦截，防线等价但 detail 文案为 Pydantic 默认而非 §8 指定文案。
3. **auth loopback 白名单含 `"testclient"`**：starlette TestClient 默认 client host；生产流量语义不变（真实请求不会携带该 host 值）。
4. **`MemoryItemSpec` 扩展 `topic_ids` / `project_ids` 可选字段**（默认空）：兑现 §8"客户端 hint 写入字段"；仅首次 insert 落库，upsert 更新路径不覆盖既有标注（保护未来 step-6 的 `pce-tag` 产出）。gemini importer 不传值，行为不变。
5. **kill switch 的 503 detail** 为 `"write endpoints disabled"`，与 token 未配置的文案（§4.1 指定）区分；plan 未规定该分支文案。
