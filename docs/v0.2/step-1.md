---
step: step-1
title: Schema 重塑与迁移路径
version: v0.2
status: draft
last_updated: 2026-05-21
derives_from: ./OVERVIEW.md#step-1--schema-重塑与迁移路径
---

> 执行状态：pending review

# step-1 — Schema 重塑与迁移路径

## 1. Step Anchor

锁定自 `docs/v0.2/OVERVIEW.md` 的 step-1 条目，原文不复述。本文档负责把该条目内的设计在文件、模型、迁移、工具层面落到实现就绪状态。

- **Objective:** 建立 `RawEvidence` / `SourceEvent` / `MemoryItem` 后端 schema 与迁移脚本；停止向 v0.1 三表写入；固化跨步骤共享的数据约定。
- **DoD anchors:**
  1. 三新表创建，字段、约束、索引符合 overview 多源语义 Schema；`(source_system, source_id)` 唯一约束作为三层共同幂等 key。
  2. `occurred_at` / `captured_at` / `evidence_cutoff_date` 三字段分工明确，不互相回填。
  3. `source_event_kind` 实现为开放枚举，推荐值已登记。
  4. `raw_body` / `raw_ref` 阈值 64KB UTF-8 bytes；checksum 用 `sha256(raw_body_bytes)`；`raw_ref` 落 `data/raw_ref/<source_system>/<sha256-prefix>/<sha256>.<ext>`。
  5. v0.1 三表写入路径停用；旧表只读保留。
- **Scope ceiling:** 不实现 importer、读取 API、写入端点；不动 Topic 表 schema（step-6）。

## 2. Current State

v0.1 schema（保持原状）：

- `raw_archive_items` (`backend/app/models/raw_archive_item.py`，迁移 `0001_create_core_tables.py`)
- `conversations` (`backend/app/models/conversation.py`)
- `message_records` (`backend/app/models/message_record.py`)
- `topics` (`backend/app/models/topic.py`，迁移 `0002`)
- 写入路径：`pce-import` CLI → `app/ingest/` → 三张 v0.1 表。

v0.2 之前没有任何 `RawEvidence` / `SourceEvent` / `MemoryItem` 痕迹；`data/` 目录不存在；`app/storage/` 不存在；`app/db/` 仅有 `base.py` 与 session 工厂。

## 3. Scope Classification

| 项 | 分类 | 触发条件 / 下一处理点 |
|---|---|---|
| Importer 改造（gemini_web 落新 schema） | deferred | step-2 |
| ChatGPT / Claude importer | deferred | step-3 |
| Memory / Timeline / Search API | deferred | step-4 |
| 写入端点与 local-only token | deferred | step-5 |
| Topic 表挂到 `MemoryItem` | deferred | step-6 |
| v0.1 三表物理 drop | deferred | v0.3 启动时确认 |
| Junction 表替代 `raw_evidence_ids` / `source_event_ids` 数组 | deferred | 当跨证据/事件聚合超过单平台 importer 场景时（无明确版本），现以 `text[]` + 应用层校验 |
| 向量 / LLM 介入 schema | not doing | v0.2 整版本范围内 |

## 4. Design Decisions

### 4.1 三张新表字段定义

字段命名沿用 overview 多源语义 Schema 章节；枚举边界与列约束在此固化。

#### `raw_evidence`

| 列 | 类型 | nullable | 备注 |
|---|---|---|---|
| `id` | Text | no | PK；ULID 或 UUIDv7，由应用层生成（沿用 v0.1 风格） |
| `source_type` | Text | no | 开放枚举；推荐值见 §4.4 |
| `source_system` | Text | no | 开放枚举；推荐值 `gemini_web` / `chatgpt` / `claude` / `did` / `console_tasks` / `pce` |
| `source_id` | Text | no | 来源系统内的稳定 ID |
| `conversation_kind` | Text | yes | `chat_product` / `agent_tool`；仅 `source_type = ai_conversation` 时填值 |
| `captured_at` | TimestampTZ | no | PCE 收到时间；写入时 server-side `now()` |
| `occurred_at` | TimestampTZ | yes | 源头真实发生时间；importer 提供 |
| `evidence_cutoff_date` | TimestampTZ | yes | 平台导出文件的导出时间 |
| `raw_format` | Text | no | 闭枚举 CHECK；`json` / `markdown` / `html` / `text` / `binary_ref` |
| `is_reference_only` | Boolean | no | `raw_ref IS NOT NULL` 时 true |
| `raw_body` | Text | yes | UTF-8 文本且 size ≤ 64KB 时填；与 `raw_ref` 互斥 |
| `raw_ref` | Text | yes | 相对 `data/raw_ref/` 的路径；与 `raw_body` 互斥 |
| `size_bytes` | BigInt | no | 原始 payload 字节数 |
| `checksum` | Text | no | `sha256(raw_body_bytes)` 十六进制 |
| `schema_version` | Text | no | 写入时固定 `"v0.2"` |
| `privacy_class` | Text | no | 闭枚举 CHECK；`public` / `personal` / `sensitive` / `secret` |
| `consent_scope` | Text | yes | 自由文本，importer 可填 |
| `metadata` | JSONB | no | `server_default '{}'` |

约束与索引：

- `UNIQUE (source_system, source_id, evidence_cutoff_date)` — 命名 `uq_raw_evidence_system_id_cutoff`；同来源同 id 不同导出窗口允许多快照。
- `UNIQUE (checksum)` — 命名 `uq_raw_evidence_checksum`；内容级去重。
- `CHECK ((raw_body IS NULL) <> (raw_ref IS NULL))` — 命名 `ck_raw_evidence_body_xor_ref`。
- `CHECK (is_reference_only = (raw_ref IS NOT NULL))` — 命名 `ck_raw_evidence_ref_flag_consistent`。
- `CHECK (raw_format IN ('json','markdown','html','text','binary_ref'))` — 命名 `ck_raw_evidence_raw_format`。
- `CHECK (privacy_class IN ('public','personal','sensitive','secret'))` — 命名 `ck_raw_evidence_privacy_class`。
- INDEX `ix_raw_evidence_source` on `(source_system, source_id)`。
- INDEX `ix_raw_evidence_captured_at` on `captured_at`。
- INDEX `ix_raw_evidence_occurred_at` on `occurred_at`。

#### `source_event`

| 列 | 类型 | nullable | 备注 |
|---|---|---|---|
| `id` | Text | no | PK |
| `raw_evidence_ids` | Text[] | no | 默认 `'{}'::text[]`；应用层保证每个元素是合法 `raw_evidence.id` |
| `kind` | Text | no | 开放枚举；推荐值 §4.4 |
| `source_system` | Text | no | |
| `source_id` | Text | no | |
| `actor` | Text | yes | |
| `project` | Text | yes | |
| `topic_ids` | Text[] | no | 默认 `'{}'`；step-6 写入实际值 |
| `occurred_at` | TimestampTZ | yes | |
| `captured_at` | TimestampTZ | no | server-side `now()` |
| `summary` | Text | yes | |
| `entities` | JSONB | no | `server_default '[]'` |
| `refs` | JSONB | no | `server_default '[]'` |
| `metadata` | JSONB | no | `server_default '{}'` |

约束与索引：

- `UNIQUE (source_system, source_id)` — 命名 `uq_source_event_system_id`。
- INDEX `ix_source_event_kind` on `kind`。
- INDEX `ix_source_event_occurred_at` on `occurred_at`。
- INDEX `ix_source_event_captured_at` on `captured_at`。
- INDEX `ix_source_event_raw_evidence_ids` on `raw_evidence_ids` USING `gin`。

#### `memory_item`

| 列 | 类型 | nullable | 备注 |
|---|---|---|---|
| `id` | Text | no | PK |
| `raw_evidence_ids` | Text[] | no | 默认 `'{}'` |
| `source_event_ids` | Text[] | no | 默认 `'{}'` |
| `memory_type` | Text | no | 开放枚举；推荐值见 §4.4 |
| `source_system` | Text | no | |
| `source_id` | Text | no | |
| `title` | Text | yes | |
| `content` | Text | yes | |
| `summary` | Text | yes | |
| `topic_ids` | Text[] | no | 默认 `'{}'` |
| `project_ids` | Text[] | no | 默认 `'{}'` |
| `importance` | Double | yes | CHECK `IS NULL OR (0 ≤ x ≤ 1)` |
| `privacy_class` | Text | no | CHECK 4 值 |
| `evidence_cutoff_date` | TimestampTZ | yes | 取自聚合 `RawEvidence` 中最新 cutoff |
| `occurred_at` | TimestampTZ | yes | |
| `created_at` | TimestampTZ | no | server-side `now()` |
| `updated_at` | TimestampTZ | no | server-side `now()`；importer 在 upsert 时显式更新 |
| `metadata` | JSONB | no | `server_default '{}'` |

约束与索引：

- `UNIQUE (source_system, source_id)` — 命名 `uq_memory_item_system_id`。
- `CHECK (importance IS NULL OR (importance >= 0 AND importance <= 1))` — `ck_memory_item_importance`。
- `CHECK (privacy_class IN ('public','personal','sensitive','secret'))` — `ck_memory_item_privacy_class`。
- INDEX `ix_memory_item_memory_type` on `memory_type`。
- INDEX `ix_memory_item_occurred_at` on `occurred_at`。
- INDEX `ix_memory_item_source` on `(source_system, source_id)`。
- INDEX `ix_memory_item_topic_ids` on `topic_ids` USING `gin`。

### 4.2 三个时间字段分工

固化在表注释与模型文档字符串中：

- `occurred_at`：源头真实发生时间；importer 提取自原始 payload；不可被其他字段回填。
- `captured_at`：PCE 写入主库的时间；DB `now()` 默认；不可被 importer 覆盖。
- `evidence_cutoff_date`：导出文件的导出时间；importer 提取自 manifest / 文件名；缺失时落 `null` 并在 `metadata.cutoff_date_missing_reason` 中记录原因。

三者互不回填的约束由代码层保证：

- 模型层不提供 `__init__` 自动填充任一字段。
- 写入工具（step-2 / step-3 用）显式接收三个参数，不使用 fallback。
- 单元测试覆盖三种缺失组合（occurred 缺失、cutoff 缺失、两者都缺失）。

### 4.3 幂等 key 与重复导入

- `RawEvidence`：`(source_system, source_id, evidence_cutoff_date)` 唯一。同来源同 id 多次导出生成多行，由 `evidence_cutoff_date` 区分。`checksum` 唯一负责内容级去重——若两次导出 payload 完全相同（含 cutoff 时间），后一次插入应被 checksum 约束拒绝；调用方需按 checksum 预查并跳过。
- `SourceEvent` / `MemoryItem`：`(source_system, source_id)` 唯一。importer 调用 upsert，把派生字段更新到最新一份 raw 的派生结果。
- step-1 不实现 upsert 工具函数（属 importer 范畴）；只保证约束与索引正确。

### 4.4 开放枚举的推荐值登记

不在 DB 层用 CHECK 约束。三处推荐值在以下位置登记：

1. 模型 docstring（`raw_evidence.py` / `source_event.py` / `memory_item.py`）。
2. `app/ingest/enums.py`（新建）：导出常量 `RECOMMENDED_SOURCE_TYPES` / `RECOMMENDED_SOURCE_SYSTEMS` / `RECOMMENDED_SOURCE_EVENT_KINDS` / `RECOMMENDED_MEMORY_TYPES`，供后续 importer / 写入端点参考。

推荐值：

| 字段 | 推荐值 |
|---|---|
| `RawEvidence.source_type` | `ai_conversation` / `mb_payload` / `lp_episode` / `did_event` / `task_event` / `diary` |
| `RawEvidence.source_system` / `SourceEvent.source_system` / `MemoryItem.source_system` | `gemini_web` / `chatgpt` / `claude` / `did` / `console_tasks` / `pce` |
| `SourceEvent.kind` | `conversation_turn` / `gemini_activity` / `reading_signal` / `work_journal_event` |
| `MemoryItem.memory_type` | `conversation` / `diary_entry` / `reading_signal` / `work_journal` / `personal_record` |

新值需在引入它的 step 文档中显式登记，并同步追加到 `enums.py`。

### 4.5 `raw_ref` 工具与目录布局

新增模块 `app/storage/raw_ref.py`，对外接口：

```python
TEXT_FORMATS: frozenset[str]  # {"json", "markdown", "html", "text"}
TEXT_THRESHOLD_BYTES: int = 64 * 1024

@dataclass(frozen=True)
class RawBlob:
    raw_body: str | None
    raw_ref: str | None
    is_reference_only: bool
    size_bytes: int
    checksum: str  # sha256 hex
    raw_format: str

def write_raw(
    *,
    source_system: str,
    payload: bytes,
    raw_format: str,
    extension: str | None = None,
    root: Path | None = None,
) -> RawBlob: ...

def read_raw(blob: RawBlob, *, root: Path | None = None) -> bytes: ...

def resolve_ref_path(source_system: str, checksum: str, extension: str) -> Path: ...
```

行为：

- `checksum = sha256(payload).hexdigest()`。
- 路径构造：`<root>/<source_system>/<checksum[:2]>/<checksum>.<extension or raw_format>`。
- 写入分支：
  - 当 `raw_format in TEXT_FORMATS` 且 `len(payload) ≤ TEXT_THRESHOLD_BYTES` 时：`raw_body = payload.decode("utf-8", errors="strict")`，`raw_ref = None`，`is_reference_only = False`，不写盘。
  - 否则：写入磁盘（若文件已存在且 checksum 一致则跳过），`raw_body = None`，`raw_ref = "<source_system>/<prefix>/<file>"`（相对 root），`is_reference_only = True`。
- 读回（`read_raw`）：`raw_body` 优先返回 `raw_body.encode("utf-8")`；否则从 `root / raw_ref` 读字节。
- 解码失败（非 UTF-8）但 `raw_format` 标为 text：抛 `InvalidRawTextError`，由 importer 决定升级为 `binary_ref` 或拒绝导入。

存储根目录解析：

- 默认 `Path(__file__).resolve().parents[3] / "data" / "raw_ref"`，即仓库根的 `data/raw_ref/`。
- 可通过 `Settings.raw_ref_root: Path` 覆盖（在 `app/core/config.py` 中新增字段，env 名 `PCE_RAW_REF_ROOT`）。
- step-1 内不强制创建 `data/imports/<platform>/` 三个 importer 目录（属 importer 关心点），仅创建 `data/raw_ref/`（懒创建，由 `write_raw` 首次写入触发）。

### 4.6 v0.1 表写入停用机制

通过 SQLAlchemy session-level event listener 实现，不依赖 importer 是否被改。

新增 `app/db/legacy_guard.py`：

```python
LEGACY_TABLES: frozenset[str] = frozenset(
    {"raw_archive_items", "conversations", "message_records"}
)

class LegacyTableWriteError(RuntimeError): ...

def install_legacy_guard(session_factory) -> None: ...
```

实现：

- 在 `Session` 的 `before_flush` 事件中扫描 `session.new` / `session.dirty` / `session.deleted`，若任一实例的 `__tablename__` 落入 `LEGACY_TABLES`，抛 `LegacyTableWriteError`，附带 `tablename` 与建议（"v0.1 表已只读保留；新数据请走 v0.2 schema"）。
- `install_legacy_guard` 在 `app/db/session.py`（如存在，否则新建）的 session factory 注册阶段调用。
- 测试环境可通过 `pytest` fixture 临时反注册（仅供保留 v0.1 模型的 schema-only 测试用，不允许业务测试使用）。

副作用与暂留：

- 现有 `app/ingest/` 与 `app/cli/import_cmd.py` 调用一旦尝试写入 v0.1 表会即刻抛错。这是预期行为：step-2 / step-3 接管前，`pce-import` 处于"无法导入新数据"状态；只读 API (`/conversations` 等) 仍可读旧数据。
- 现有写路径测试需要逐个标记 `@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")`。step-1 完成时这些测试整体跳过，不删除——它们作为 v0.2 importer 重写的参考样本，由 step-2 / step-3 决定删除或替换。

### 4.7 Topic 表暂不动

step-1 不修改 `topics` 表与 `conversations.topic_ids` 列。`MemoryItem.topic_ids` 是新列，初始为空数组；step-6 负责把 v0.1 Topic 规则迁移到 `MemoryItem`。

## 5. File & Module Impact

新建：

- `backend/app/models/raw_evidence.py`
- `backend/app/models/source_event.py`
- `backend/app/models/memory_item.py`
- `backend/app/storage/__init__.py`
- `backend/app/storage/raw_ref.py`
- `backend/app/db/legacy_guard.py`
- `backend/app/ingest/enums.py`
- `backend/alembic/versions/0003_v02_schema.py`
- `backend/tests/storage/__init__.py`
- `backend/tests/storage/test_raw_ref.py`
- `backend/tests/db/__init__.py`
- `backend/tests/db/test_legacy_guard.py`
- `backend/tests/models/__init__.py`
- `backend/tests/models/test_v02_schema_constraints.py`

修改：

- `backend/app/core/config.py` — 新增 `raw_ref_root: Path | None = None` 字段。
- `backend/app/db/session.py`（或当前 session factory 所在文件）— 注册 `install_legacy_guard`。若该文件不存在，step-1 同步建立。
- `backend/app/models/__init__.py` — import 新模型，使 Alembic autogenerate / metadata 可见。
- `backend/tests/conftest.py`（若存在）— 在测试 session 中默认安装 legacy guard；提供 `legacy_guard_disabled` fixture 仅供 schema 元测试使用。
- 旧测试文件标记 skip：
  - `backend/tests/test_import_pipeline.py`
  - `backend/tests/ingest/test_gemini_web.py` 中所有写入 v0.1 表的用例
  - `backend/tests/api/test_conversations.py` 等依赖 v0.1 写入路径的用例

不动：

- `backend/app/models/raw_archive_item.py` / `conversation.py` / `message_record.py` / `topic.py`（保持只读保留）。
- `backend/app/api/*`（读路径保留兼容）。
- `backend/app/ingest/gemini_web.py`（由 step-2 改）。

## 6. Alembic Migration

文件：`backend/alembic/versions/0003_v02_schema.py`

```
revision = "0003"
down_revision = "0002"
```

`upgrade()`：

1. `op.create_table("raw_evidence", ...)` 按 §4.1 字段、约束、索引顺序创建。
2. `op.create_table("source_event", ...)`。
3. `op.create_table("memory_item", ...)`。
4. 不动 `raw_archive_items` / `conversations` / `message_records` / `topics`。

`downgrade()`：按反序 drop 三张新表与所有显式索引；不动 v0.1 表。

迁移幂等性：标准 Alembic 风格；不引入数据迁移逻辑（v0.1 数据通过 step-2 / step-3 重导回收）。

## 7. Test Plan

### 7.1 Migration smoke

`backend/tests/models/test_v02_schema_constraints.py`（使用 `legacy_guard_disabled` fixture 仅在元测试期允许触碰 v0.1 表元数据）：

- `alembic upgrade head` 后三张新表存在；列、约束、索引匹配 §4.1 声明（通过 `inspect(engine)` 校验）。
- `alembic downgrade -1` 可回到 0002；旧表数据无任何变化。
- 重新 `upgrade head` 幂等。

### 7.2 约束行为

`test_v02_schema_constraints.py` 覆盖：

- `RawEvidence`：
  - `(source_system, source_id, evidence_cutoff_date)` 重复插入抛 `IntegrityError`；不同 cutoff 可共存。
  - `checksum` 重复抛 `IntegrityError`。
  - `raw_body` 与 `raw_ref` 同时为空 / 同时非空 都被 CHECK 拒绝。
  - `is_reference_only` 与 `raw_ref` 不一致时 CHECK 拒绝。
  - `raw_format` 非白名单值拒绝；`privacy_class` 同理。
- `SourceEvent`：`(source_system, source_id)` 重复拒绝。
- `MemoryItem`：`(source_system, source_id)` 重复拒绝；`importance` 越界 / 负值拒绝；`privacy_class` 非白名单拒绝。

### 7.3 `raw_ref` 工具

`backend/tests/storage/test_raw_ref.py`：

- 文本 < 64KB（如 `raw_format="json"`）：`raw_body` 非空，`raw_ref` 为 `None`，不写盘。
- 文本 = 64KB（边界，按 UTF-8 byte 计）：仍走 inline。
- 文本 > 64KB：写盘到 `<root>/<source_system>/<prefix>/<sha256>.<ext>`；`raw_body` 为 `None`。
- 二进制（`raw_format="binary_ref"`）：无论大小一律写盘。
- 同 payload 二次 `write_raw` 路径相同；若文件已存在跳过覆盖。
- `read_raw` 对 inline 与 ref 两种情况均能还原原 bytes。
- 非 UTF-8 bytes 标为 `raw_format="text"` 时抛 `InvalidRawTextError`。

测试使用 `tmp_path` 作为 root，不写仓库 `data/`。

### 7.4 Legacy guard

`backend/tests/db/test_legacy_guard.py`：

- 装载 guard 后，对 `raw_archive_items` / `conversations` / `message_records` 的 `add` + `commit` 抛 `LegacyTableWriteError`。
- `update` 与 `delete` 同样被拒绝。
- 对 `topics` 的写入仍允许（只读保留范围只含三表）。
- 对 `raw_evidence` / `source_event` / `memory_item` 的写入允许。
- 通过 `legacy_guard_disabled` fixture 反注册后，旧表写入恢复（仅供 schema 元测试使用）。

### 7.5 旧测试 skip 验证

确认所有写 v0.1 表的 pytest 用例被 `@pytest.mark.skip` 标记后整体 `pytest` 退出码为 0，且 skipped 数 ≥ 标记数量。

## 8. Phased Execution

可在单次实现 PR 内完成，但分阶段降低 review 风险：

1. **Phase A — Schema 落地**：新模型 + Alembic 0003 + 模型 `__init__` 注册 + §7.1 + §7.2 测试。
2. **Phase B — `raw_ref` 工具**：`app/storage/raw_ref.py` + config 字段 + §7.3 测试。
3. **Phase C — Legacy guard 与旧测试 skip**：`legacy_guard.py` + session 注册 + 旧测试标记 + §7.4 + §7.5。
4. **Phase D — `enums.py` 与模型 docstring 登记**：开放枚举推荐值落代码。

Phase 顺序不强制；A / B / C 之间无代码依赖，但 review 建议按上述顺序提交。

## 9. Constraints & Invariants

- 字段命名、约束命名一旦在 Alembic 0003 中固化，后续 step 不得擅自重命名；如需改动须经 Active Deviations 流程。
- `raw_body` 与 `raw_ref` 永远互斥；任何 importer 不得手工组合两者。
- `schema_version` 由 step-1 锁定为字符串 `"v0.2"`；importer 在写入时填该值。
- 三个时间字段不得在数据库 trigger 中互相回填；语义清晰是 v0.2 立项目标之一。
- legacy guard 抛出的异常不应被业务代码静默捕获——它是设计意图，遇到即应停下并迁移到新 schema。

## 10. Open Risks

- **`data/raw_ref/` 的备份策略未定**：v0.2 仅约定路径与写入逻辑；备份归用户手动。若后续 step-2 / step-3 真实导入产生大量大文本，需要在 v0.3 OVERVIEW 中明确备份与 GC 策略。当前 step 不做。
- **`(checksum)` 唯一 + `(source_system, source_id, evidence_cutoff_date)` 唯一双约束**可能在边界场景（同一 raw 被两个 source_system 引用）产生 `IntegrityError`。判断：v0.2 范围内三平台导出互不重叠，风险可控；若日后出现跨系统引用同一 blob，应改为 `(source_system, source_id, evidence_cutoff_date)` 唯一 + `checksum` 普通索引。当前 step 选择强约束以暴露问题，不做提前妥协。
- **`raw_evidence_ids` / `source_event_ids` 用 `text[]`** 牺牲 FK referential integrity，由应用层保证。若后续出现孤立引用，需要引入 junction 表或 PostgreSQL `EXCLUDE` 约束。当前 step 不做。
- **旧测试集合 skip 后**，CI 覆盖率会下降一段时间，直到 step-2 / step-3 用新测试覆盖。step-2 起草时需注意覆盖度回升。

## 11. Step DoD Closure Map

本节是规划阶段的索引，不代表已完成状态。实现期间逐项核对 OVERVIEW 中 step-1 DoD 的对应实现位置：

1. 三新表 + `(source_system, source_id)` 等约束 → §4.1 + §6 + §7.2。
2. 三时间字段分工 → §4.2 + 模型 docstring + §7.2。
3. `source_event_kind` 开放枚举 + 推荐值登记 → §4.4 + `enums.py`。
4. `raw_body` / `raw_ref` 阈值与路径 → §4.5 + §7.3。
5. v0.1 写入停用 → §4.6 + §7.4 + 旧测试 skip。

实际完成状态以 PR / commit 与对应测试通过情况为准，不在本文档中维护。

## 12. Deviations

### 12.1 `metadata` → `metadata_` 列名映射（better-approach）

**实际实现：** `RawEvidence` / `SourceEvent` / `MemoryItem` 三个模型的 `metadata` 字段均以 `metadata_` 作为 Python 属性名，并通过 `mapped_column("metadata", ...)` 映射到数据库 `metadata` 列。

**原因：** SQLAlchemy DeclarativeBase 保留 `metadata` 属性名（用于 `MetaData` 对象），直接命名 `metadata` 会抛 `InvalidRequestError`。这与 v0.1 模型（`raw_archive_item.py` 等）的既有约定完全一致。

**影响：** 数据库列名不变，仍为 `metadata`；只影响 Python 层引用方式（`obj.metadata_`）。不影响后续 step 的任何接口约定。

### 12.2 `conftest.py` `legacy_guard_disabled` fixture 使用 module scope

**原因：** `migrated_engine` fixture 是 module-scoped，pytest 要求其依赖的 fixture scope ≥ module，故 `legacy_guard_disabled` 声明为 `scope="module"`。

### 12.3 `RawEvidence` NULL cutoff 幂等性：复合唯一约束改为两个 partial unique index（doc-code-inconsistency）

**实际实现：** 移除原计划的 `UNIQUE (source_system, source_id, evidence_cutoff_date)` 普通约束，改为：
- `uq_raw_evidence_system_id_cutoff`：partial index on `(source_system, source_id, evidence_cutoff_date) WHERE evidence_cutoff_date IS NOT NULL`
- `uq_raw_evidence_system_id_null_cutoff`：partial index on `(source_system, source_id) WHERE evidence_cutoff_date IS NULL`

**原因：** PostgreSQL 普通 UNIQUE 约束将 NULL 视为不等于任何值（包括另一个 NULL），导致 `(sys, id, NULL)` 可重复插入。平台导出文件解析失败时 cutoff 落 NULL，此场景下原计划约束无法保证幂等。

**影响：** Alembic 0003 迁移、`raw_evidence.py` 模型的 `__table_args__` 均已更新。约束名称（及相关测试的 match 字符串）已同步更新。

### 12.4 legacy guard 覆盖 Core DML 路径（doc-code-inconsistency）

**实际实现：**
- `legacy_guard.py` 新增 `_before_execute` 引擎级事件监听（`ConnectionEvents.before_execute`），拦截 Core `session.execute(insert/update/delete(...))`。
- `install_legacy_guard(session_factory, engine=None)` 新增 `engine` 参数；未传入时自动从 `session_factory.kw['bind']` 获取；同时安装 `before_flush`（ORM 路径）与 `before_execute`（Core DML 路径）。
- `import_cmd.py` 和 `tag_cmd.py` 各自创建的本地 `session_factory` 上调用 `install_legacy_guard`，消除绕过漏洞。

**原因：** `import_cmd.py` 使用 Core `insert(Conversation)` / `insert(MessageRecord)` 语句，绕过了原 `before_flush` 监听；且自建 `sessionmaker` 未挂载 guard。

### 12.5 `raw_ref.py` 读取 `Settings.raw_ref_root`（doc-code-inconsistency）

**实际实现：** `_default_root()` 延迟导入 settings，优先返回 `settings.raw_ref_root`，为 None 时回退到仓库默认路径。

**原因：** 原实现中 `PCE_RAW_REF_ROOT` 环境变量配置了 `settings.raw_ref_root` 但 `_default_root()` 从未读取它，导致 env 覆盖静默失效。
