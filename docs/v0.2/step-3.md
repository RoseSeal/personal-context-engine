---
step: step-3
title: ChatGPT 与 Claude 导入接入
version: v0.2
status: active
last_updated: 2026-07-19
derives_from: ./OVERVIEW.md#step-3--chatgpt-与-claude-导入接入
---

> 执行状态：Phase A–E completed（2026-07-19，全量 175 passed / 11 skipped）。
> Phase F 进度（2026-07-20）：**Claude 侧完成**——真实导出（`data/imports/claude/account-1-export-2026-07-20`，无 account_label 单账号）导入主库 339 conversations / 6285 `conversation_turn`，幂等重导验证通过（0 created / 339 skipped same cutoff），`pce-tag` 已覆盖（276 tagged / 63 无关键词命中）；DoD #1–4 在 Claude 侧均达成。**ChatGPT 侧待官方导出**——OpenAI 邮件告知导出文件需数日准备，文件到位后按同流程执行。
>
> 实现偏差记录（均在契约允许范围内）：
> - `ChatgptParser.parse` / `ClaudeParser.parse` 增加 keyword-only `export_date_override: date | None = None`（§4.5 cli_override 需要，与 `GeminiWebParser.parse` 形态一致）。
> - §6.4 计划的二进制 fixture zip 改为测试内 `tmp_path` 动态构造（等价覆盖，避免二进制 fixture 入库不可审查）。
> - `_build_re_metadata`（gemini 平台专属 metadata 构造）保留在 `import_cmd.py`，未迁入 writer（§4.1 允许"删除或迁移"，其无跨平台复用价值）。

# step-3 — ChatGPT 与 Claude 导入接入

## 1. Step Anchor

锁定自 `docs/v0.2/OVERVIEW.md` 的 step-3 条目，原文不复述。

- **Objective:** 实现 ChatGPT 与 Claude 官方 data export 解析器；按真正 conversation 粒度落 `conversation_turn` `SourceEvent`；由 `MemoryItem` 聚合多轮。
- **DoD anchors:**
  1. ChatGPT 与 Claude 真实导出文件可解析：一个 conversation → 多条 `conversation_turn` `SourceEvent`，由一条 `MemoryItem` 聚合。
  2. `evidence_cutoff_date` 取自导出文件的导出时间；无可解析时间时落 `null` 并在 metadata 中记录原因。
  3. 同 `(source_system, source_conversation_id)` 多次全量导出幂等：`RawEvidence` 保留历史快照；`SourceEvent` / `MemoryItem` upsert。
  4. 三平台共享 `MemoryItem` schema，差异仅体现在 `SourceEvent.kind` 与 importer。
- **Scope ceiling:** 不接 agent_tool 平台；不实现 chunk classifier；不修改读取 API 端点（step-4）。

## 2. Current State (post step-2)

step-2 已落地：

- `app/ingest/base.py` 含 `ParsedActivity`、`ParsedConversation`（v0.1 遗留）、`ParseError`、`ParseResult`。
- `app/ingest/gemini_web.py` 内 `_compute_source_id` / `_serialize_activity_fragment` / `_serialize_node`、`GeminiWebParser` / `GeminiWebParseResult`。
- `app/cli/import_cmd.py` 包含 `import_gemini_web` / `ImportSummaryV2`，以及内联的三层 upsert helper：`_write_activity_batch` / `_find_existing_raw_evidence` / `_build_re_metadata` / `_build_summary` / `_extract_title`。
- migration `0004_relax_raw_evidence_checksum_unique.py` 已合入；`raw_evidence.checksum` 现为非唯一索引。

可观察到的内聚边界：step-2 的三层写入逻辑 **平台无关** 的部分约占 70%（事务、partial-unique 查询、upsert ON CONFLICT、metadata 构造），平台相关的只是字段值与 `kind`。step-3 一开始就抽出去，避免 ChatGPT/Claude importer 复制粘贴整段。

## 3. Scope Classification

| 项 | 分类 | 触发条件 / 下一处理点 |
|---|---|---|
| agent_tool 平台（Claude Code / Codex / Gemini CLI） | not doing | v0.2 整版本范围内 |
| chunk classifier（user-intent / discussion / artifact） | not doing | 同上 |
| Memory / Timeline / Search API | deferred | step-4 |
| Topic 标注 | deferred | step-6 |
| ChatGPT export filename / manifest 解析 cutoff | deferred | 当存在稳定可识别 pattern 时；本步骤先用 zip mtime + CLI override |
| Claude 同上 | deferred | 同上 |
| ChatGPT mapping 树状结构的分支处理（多 leaf / 编辑历史） | not doing | 取 `current_node` 一条主链即可；分支语义在 v0.2 内无消费方 |

## 4. Design Decisions

### 4.1 共享三层 writer 抽出

新建 `app/ingest/v02_writer.py`，承载 step-2 现在内联在 `import_cmd.py` 的写入逻辑。对外暴露：

```python
@dataclass(frozen=True)
class RawEvidenceSpec:
    source_type: str
    source_system: str
    source_id: str
    conversation_kind: str | None
    occurred_at: datetime | None
    evidence_cutoff_date: datetime | None
    payload: bytes
    raw_format: str
    extension: str | None
    privacy_class: str
    consent_scope: str | None
    metadata: dict[str, Any]

@dataclass(frozen=True)
class SourceEventSpec:
    source_id: str
    kind: str
    occurred_at: datetime | None
    actor: str | None
    project: str | None
    summary: str | None
    entities: list[dict[str, Any]]
    refs: list[dict[str, Any]]
    metadata: dict[str, Any]

@dataclass(frozen=True)
class MemoryItemSpec:
    source_id: str
    memory_type: str
    title: str | None
    content: str | None
    summary: str | None
    importance: float | None
    privacy_class: str
    occurred_at: datetime | None
    evidence_cutoff_date: datetime | None
    metadata: dict[str, Any]

SourceEventStatus = Literal["created", "updated"]
RawEvidenceStatus = Literal["created", "reused_same_cutoff"]
MemoryItemStatus = Literal["created", "updated"]

@dataclass(frozen=True)
class WriteResult:
    raw_evidence_id: str
    raw_evidence_status: RawEvidenceStatus
    source_event_ids: list[str]            # 与入参 events 顺序一致
    source_event_statuses: list[SourceEventStatus]  # 与 source_event_ids 平行
    memory_item_id: str
    memory_item_status: MemoryItemStatus

@dataclass(frozen=True)
class WriteCounters:
    re_created: int
    re_skipped_same_cutoff: int
    se_created: int
    se_updated: int
    mi_created: int
    mi_updated: int

    @classmethod
    def aggregate(cls, results: Iterable[WriteResult]) -> "WriteCounters": ...

def write_three_layers(
    session,
    *,
    raw: RawEvidenceSpec,
    events: list[SourceEventSpec],
    memory: MemoryItemSpec,
) -> WriteResult: ...

def find_existing_raw_evidence(
    session,
    *,
    source_system: str,
    source_id: str,
    evidence_cutoff_date: datetime | None,
) -> str | None: ...
```

`write_three_layers` 行为：

1. 调用 `write_raw(...)` 序列化 `raw.payload`。
2. `find_existing_raw_evidence(source_system, source_id, evidence_cutoff_date)`；命中则 `raw_evidence_id = existing_id`，`raw_evidence_status = "reused_same_cutoff"`。
3. 否则应用层生成 `re_id = str(uuid4())`，插入 `RawEvidence`，`raw_evidence_status = "created"`。
4. 对每条 `SourceEventSpec`（按入参顺序）：
   - 先 `SELECT id FROM source_event WHERE (source_system, source_id) = (...)` 拿存在性；存在则 `se_id = existing_id`，`status = "updated"`；不存在则生成新 `se_id`，`status = "created"`。
   - 执行 `INSERT ... ON CONFLICT (source_system, source_id) DO UPDATE`：`raw_evidence_ids = _append_unique_preserve_order(existing, [re_id])`、`captured_at = now()`、其余字段刷新到入参值。
   - 把 `(se_id, status)` 追加到结果列表，**顺序与入参 events 一致**。
5. `MemoryItemSpec`：
   - 同样先 SELECT 拿存在性 → `mi_id` 与 `memory_item_status`。
   - upsert：`raw_evidence_ids = _append_unique_preserve_order(existing, [re_id])`；`source_event_ids = _append_unique_preserve_order(existing, all_event_ids_in_input_order)`；`evidence_cutoff_date = GREATEST(existing, new)`（`NULL` 视为最小）；`updated_at = now()`；其余字段刷新。
6. 返回 `WriteResult`。

`_append_unique_preserve_order(existing: list[str], new: list[str]) -> list[str]` 行为：返回 `existing` 的原始顺序 + `new` 中不在 `existing` 内的元素（按 `new` 的输入顺序追加）。实现纯 Python，不下推到 SQL——避免依赖 PostgreSQL `unnest WITH ORDINALITY` 的可读性陷阱。具体写入方式：

- upsert SQL 用 `RETURNING id, raw_evidence_ids, source_event_ids` 拿到 upsert 后的状态；
- 实际 set 值在应用层先 SELECT 现有数组、合并后再 UPDATE；为简化，改成两段：先 SELECT 现有 → 应用层算合并后数组 → INSERT ... ON CONFLICT DO UPDATE 把合并好的整个数组写回。两段在同一事务内执行，并发由 `(source_system, source_id)` 唯一约束兜底（冲突时整事务回滚重试由调用方决定；v0.2 内 importer 是串行批量、写端点是 local-only 低并发，重试不强制实现）。

step-2 的 `_write_activity_batch` 改造：对每条 `ParsedActivity` 构造一组 `(RawEvidenceSpec, [SourceEventSpec], MemoryItemSpec)`，调用 `write_three_layers`；外层把多个 `WriteResult` 通过 `WriteCounters.aggregate` 归并为现有 CLI `ImportSummaryV2` 字段。`import_cmd.py` 内的 `_find_existing_raw_evidence` / `_build_re_metadata` 删除或迁移至 writer 模块。

ChatGPT / Claude importer 直接复用 `write_three_layers`；step-5 写端点同样复用，并把 `WriteResult` 直接映射为 `IngestAck`（详见 step-5 §4.4）。

### 4.2 ChatGPT 解析器

文件：`app/ingest/chatgpt.py`。

#### 4.2.1 输入识别

ChatGPT data export 是 zip，含 `conversations.json`（数组）+ `user.json` + 其他 (`chat.html`, `message_feedback.json`, ...）。解析器只读 `conversations.json`。

输入支持：zip / 目录 / 单独 `conversations.json` 文件（开发者测试用）。`GeminiWebParser._load_export_from_zip` 的 zip 入口可以泛化抽出，本步骤复用原代码（`zipfile.ZipFile` 直读 `conversations.json` 成员）。

#### 4.2.2 数据形态

`conversations.json` 是数组，每条 conversation 形如：

```jsonc
{
  "title": "string|null",
  "create_time": 1700000000.0,
  "update_time": 1700000000.0,
  "conversation_id": "uuid",
  "current_node": "msg-id-N",
  "mapping": {
    "msg-id-X": {
      "id": "msg-id-X",
      "message": {
        "id": "msg-id-X",
        "author": {"role": "user"|"assistant"|"system"|"tool", ...},
        "create_time": 1700000010.0,
        "content": {"content_type": "text", "parts": ["..."]} | { ... other types ... }
      },
      "parent": "msg-id-Y",
      "children": ["msg-id-Z", ...]
    }
  }
}
```

#### 4.2.3 主链重建

ChatGPT 的 `mapping` 是树（编辑分支、regenerate 产生新 leaf）。导入只取一条主链：

- 从 `current_node` 向 `parent` 回溯到根（`parent IS NULL`），得到节点列表，**反转后**即时间顺序。
- 节点中 `message IS NULL` 或 `author.role IN {"system", "tool"}` 跳过；保留 `user` 与 `assistant`。
- `content.content_type != "text"`（含 `multimodal_text` / `code` / `execution_output` 等）：v0.2 范围内**保留为文本**——把 `content.parts` 中所有 `str` 元素 `"\n".join`；非 str 元素（dict / list）`json.dumps(part, ensure_ascii=False)`；在 metadata 中记录 `non_text_content_type=<content_type>`。
- `parts` 为空或全空白的消息丢弃。

#### 4.2.4 中间体

新增到 `app/ingest/base.py`：

```python
@dataclass(frozen=True)
class ParsedTurn:
    source_id: str                  # 跨 ParsedConversationV2 全局唯一
    occurred_at: datetime | None
    role: str                       # "user" | "assistant"
    content: str
    metadata: dict[str, Any]

@dataclass(frozen=True)
class ParsedConversationV2:
    source_id: str                  # conversation-level 稳定 id
    title: str | None
    started_at: datetime | None     # 主链首条消息时间
    updated_at: datetime | None     # 主链末条消息时间
    turns: list[ParsedTurn]
    raw_payload: bytes              # 该 conversation 在 conversations.json 中对应 dict 的 json.dumps bytes
    raw_format: str                 # "json"
    metadata: dict[str, Any]
```

v0.1 遗留的 `ParsedConversation` / `ParsedMessage` 在本步骤起停止使用，但不删除（v0.1 测试已 skip，删除属 cleanup 范畴）。

#### 4.2.5 source_id 策略

- `ParsedConversationV2.source_id = f"chatgpt:conv:{conversation_id}"`，附 account-label 时 `account:<label>:chatgpt:conv:<conversation_id>`。
- `ParsedTurn.source_id = f"chatgpt:msg:{message_id}"`，附 account-label 时同上。
- 不再用 hash——ChatGPT 自己已提供稳定 UUID。

#### 4.2.6 解析器接口

```python
@dataclass(frozen=True)
class ChatgptParseResult:
    conversations: list[ParsedConversationV2]
    source_filename: str
    export_cutoff: datetime | None
    cutoff_source: str  # cli_override | zip_mtime | unknown

class ChatgptParser:
    def __init__(self, account_label: str | None = None) -> None: ...
    def parse(self, path: Path) -> ChatgptParseResult: ...
```

### 4.3 Claude 解析器

文件：`app/ingest/claude.py`。

#### 4.3.1 数据形态

Claude data export 是 zip，含 `conversations.json`（数组）+ `users.json` + `projects.json`。结构（按当前已知 schema，2025–2026 周期）：

```jsonc
{
  "uuid": "conv-uuid",
  "name": "string",
  "created_at": "2025-01-01T00:00:00.000000+00:00",
  "updated_at": "...",
  "chat_messages": [
    {
      "uuid": "msg-uuid",
      "text": "string",
      "sender": "human" | "assistant",
      "created_at": "...",
      "updated_at": "...",
      "attachments": [...],
      "files": [...]
    }
  ]
}
```

#### 4.3.2 主链重建

Claude 是扁平的 `chat_messages` 数组，无 mapping 树。直接按 `created_at` 升序使用；`sender == "human"` → `role = "user"`；`sender == "assistant"` → `role = "assistant"`；其他角色（如 v0.x export 出现的 `tool`）丢弃并在 metadata 中记录跳过条目数。

`text` 为空 + `attachments` / `files` 非空时：`content` 退化为 `f"[attached {len(attachments)+len(files)} item(s)]"`；附件 / 文件 href 写入 `ParsedTurn.metadata.attachments`。

#### 4.3.3 source_id 策略

- `ParsedConversationV2.source_id = f"claude:conv:{uuid}"`。
- `ParsedTurn.source_id = f"claude:msg:{uuid}"`。
- 同样 account-label 前缀化。

#### 4.3.4 解析器接口

```python
@dataclass(frozen=True)
class ClaudeParseResult:
    conversations: list[ParsedConversationV2]
    source_filename: str
    export_cutoff: datetime | None
    cutoff_source: str

class ClaudeParser:
    def __init__(self, account_label: str | None = None) -> None: ...
    def parse(self, path: Path) -> ClaudeParseResult: ...
```

### 4.4 三层落库映射（ChatGPT / Claude 共用）

每条 `ParsedConversationV2` 写入：

#### `RawEvidence`（1 条 per conversation per cutoff）

| 字段 | 取值 |
|---|---|
| `source_type` | `"ai_conversation"` |
| `source_system` | `"chatgpt"` 或 `"claude"` |
| `source_id` | `ParsedConversationV2.source_id` |
| `conversation_kind` | `"chat_product"` |
| `occurred_at` | `started_at`（主链首条）；不可用时 `None` |
| `evidence_cutoff_date` | `*ParseResult.export_cutoff` |
| `raw_format` | `"json"` |
| `payload` | `json.dumps(<该 conversation dict>, ensure_ascii=False, sort_keys=True).encode("utf-8")` |
| `privacy_class` | `"personal"` |
| `metadata` | `{"export_format": "<chatgpt\|claude>_data_export", "account_label": label?, "cutoff_source": ..., "turn_count": N, "skipped_role_count": M}` |

`sort_keys=True` 保证同一 conversation 跨次导出 JSON 字节稳定；payload 因此 checksum 稳定（即便底层 checksum 不再唯一，也利于跨源内容查询）。

#### `SourceEvent`（N 条 per conversation，每条对应一个 turn）

| 字段 | 取值 |
|---|---|
| `raw_evidence_ids` | `[<conv_re_id>]`（同 conversation 内多 turn 共享一条 RawEvidence） |
| `kind` | `"conversation_turn"` |
| `source_system` | 同上 |
| `source_id` | `ParsedTurn.source_id` |
| `actor` | `ParsedTurn.role`（`user` / `assistant`） |
| `occurred_at` | `ParsedTurn.occurred_at` |
| `summary` | `ParsedTurn.content[:200]` |
| `refs` | `[{"type": "attachment", "href": ...}, ...]`（仅 Claude；ChatGPT 暂无 attachment 提取） |
| `metadata` | `{"role": role, "turn_index": i, "non_text_content_type": str?, "account_label": label?}` |

#### `MemoryItem`（1 条 per conversation）

| 字段 | 取值 |
|---|---|
| `raw_evidence_ids` | `[<conv_re_id>]` |
| `source_event_ids` | `[<turn_se_id> for each turn]` |
| `memory_type` | `"conversation"` |
| `source_system` / `source_id` | 同 `RawEvidence` |
| `title` | `ParsedConversationV2.title`；为空字符串时 `None`，不伪造 |
| `content` | turns 按时间顺序拼接：`"\n\n".join(f"### {turn.role}\n{turn.content}" for turn in turns)` |
| `summary` | `_build_summary(first_user_turn.content, first_assistant_turn.content)`（沿用 step-2 的 helper，迁移到 writer 模块） |
| `topic_ids` | `[]` |
| `importance` | `None` |
| `privacy_class` | `"personal"` |
| `evidence_cutoff_date` | `export_cutoff` |
| `occurred_at` | `started_at` |
| `metadata` | `{"account_label": label?, "turn_count": N, "first_role": "user", "last_role": ..., "platform_export_create_time": iso?, "platform_export_update_time": iso?}` |

### 4.5 evidence_cutoff_date 提取策略

ChatGPT / Claude 的导出文件命名与 manifest 均无稳定可解析模式（参 §3 deferred 项）。本步骤仅实现两级：

1. **CLI override**：`pce-import --export-date YYYY-MM-DD`；`cutoff_source = "cli_override"`。
2. **Zip mtime**：当输入是 zip 时取 `Path.stat().st_mtime`；`cutoff_source = "zip_mtime"`。
3. **Fallback**：`None`，`cutoff_source = "unknown"`，`RawEvidence.metadata.cutoff_date_missing_reason = "no_filename_pattern_no_manifest_no_zip_mtime"`。

目录或裸 `conversations.json` 输入 + 无 `--export-date` → `unknown`。这是 v0.2 内对 ChatGPT/Claude 已知的最佳策略；如未来 OpenAI / Anthropic 引入稳定 manifest，开新 step 加分支。

### 4.6 CLI 改造

`app/cli/import_cmd.py` 已含 `import_gemini_web` + `pce-import` 入口。本步骤：

- 新增 `import_chatgpt(path, *, db_url=None, dry_run=False, account_label=None, export_date=None, batch_size=100) -> ImportSummaryV2`。
- 新增 `import_claude(...)` 同上签名。
- `main()` 入口扩展子命令：
  - `pce-import gemini-web [--file PATH] [其他参数]`
  - `pce-import chatgpt [--file PATH] [其他参数]`
  - `pce-import claude [--file PATH] [其他参数]`
  - 兼容性：当无子命令而仅给 `--file` 时，从文件类型推断（zip 顶层是否含 `Takeout/My Activity/Gemini Apps/` → gemini-web；是否含 `conversations.json` + `user.json` → chatgpt；是否含 `conversations.json` + `users.json` → claude；歧义时报错）。推断仅作为便利，不写入 OVERVIEW DoD。
- 缺省 `--file` 时扫描对应 `data/imports/<source_system>/` 子目录。
- `ImportSummaryV2` 沿用，新增计数字段 `turns_total: int = 0`（gemini-web 始终 0；ChatGPT/Claude 计入主链 turn 总数）。

### 4.7 解析器去耦 zip 读取

step-2 的 `GeminiWebParser._load_export_from_zip` / `_select_zip_member` 与 ChatGPT/Claude 共用度高。本步骤把 zip 入口提到 `app/ingest/zip_utils.py`：

```python
def open_export_member(zip_path: Path, candidates: tuple[str, ...]) -> tuple[bytes, str]:
    """打开 zip 中首个命中的成员，返回 (raw bytes, member_name)。"""

def list_export_members(zip_path: Path, suffix: str) -> list[str]: ...
```

三个解析器各自传入候选成员名集合（gemini_web 传 `_PREFERRED_HTML_MEMBERS`；chatgpt / claude 传 `("conversations.json",)`）。`GeminiWebParser._load_export_from_zip` 重构为调用 `open_export_member`，行为不变。

### 4.8 ChatGPT 内容分支：非文本 content_type 处理

ChatGPT 的 `content.content_type` 已知值（按当前 OpenAI export schema）：

| content_type | 处理 |
|---|---|
| `text` | `parts` 直接 `"\n".join` |
| `multimodal_text` | `parts` 中 str 部分 join；非 str（如 image 引用 dict）`json.dumps`；metadata 记 `non_text_content_type` |
| `code` | `parts` 当作代码文本 join；语言信息保留到 metadata（若有） |
| `execution_output` / `tool_result` / `system_error` | 同 `code` 处理；不丢弃 |
| 其他未知 | 同 `multimodal_text`；metadata 标 `non_text_content_type_unknown=true` |

不在 v0.2 内做语义级 chunk 分类（OVERVIEW Out of Scope）。所有 turn 一律 `kind = conversation_turn`。

## 5. File & Module Impact

新建：

- `backend/app/ingest/v02_writer.py`（§4.1）
- `backend/app/ingest/zip_utils.py`（§4.7）
- `backend/app/ingest/chatgpt.py`（§4.2）
- `backend/app/ingest/claude.py`（§4.3）
- `backend/tests/ingest/test_chatgpt.py`
- `backend/tests/ingest/test_claude.py`
- `backend/tests/ingest/test_v02_writer.py`
- `backend/tests/fixtures/chatgpt/`（fixture 样本，见 §6.4）
- `backend/tests/fixtures/claude/`
- `backend/tests/cli/test_import_cmd_chatgpt.py`
- `backend/tests/cli/test_import_cmd_claude.py`

修改：

- `backend/app/ingest/base.py` — 新增 `ParsedTurn` / `ParsedConversationV2`；保留旧 dataclass。
- `backend/app/ingest/gemini_web.py` — `_load_export_from_zip` / `_select_zip_member` 改用 `zip_utils`；其余不变。
- `backend/app/cli/import_cmd.py` — 抽出 `_write_activity_batch` / `_find_existing_raw_evidence` / `_build_re_metadata` 到 `v02_writer.py`；`import_gemini_web` 改造为调用 `write_three_layers`；新增 `import_chatgpt` / `import_claude`；`main()` 子命令化。
- `backend/tests/ingest/test_gemini_web_v02.py` — 验证 zip_utils 重构后行为不变。
- `backend/tests/cli/test_import_cmd_v02.py` — 兼容子命令化的入参；保留默认推断分支测试。
- `backend/pyproject.toml` — `pce-import` 入口保持 `app.cli.import_cmd:main`，子命令解析内部接管。
- 根 `.gitignore` — 确保 `data/imports/chatgpt/` 与 `data/imports/claude/` 不入库（`data/` 整体 ignore 已覆盖）。

不动：

- `app/models/*`、`app/storage/raw_ref.py`、`app/db/*`（step-1 已稳定）。
- v0.1 三表与读 API（step-4 替换）。

## 6. Test Plan

### 6.1 共享 writer 单元

`test_v02_writer.py`：

- 提供合成 `RawEvidenceSpec` + 一组 `SourceEventSpec` + `MemoryItemSpec`，调用 `write_three_layers` 后三表行数符合预期。
- 二次调用同 spec → `re_skipped_same_cutoff == 1`、行数不变。
- 不同 `evidence_cutoff_date` 同 `source_id` → `RawEvidence` 两行；`SourceEvent` / `MemoryItem` 仍单行，`raw_evidence_ids` 与 `source_event_ids` 各自累积。
- `NULL` vs 有值 cutoff 共存验证（partial unique 配合）。
- gemini-web 的 `_write_activity_batch` 改造后行为回归通过（`test_gemini_web_v02.py` 现有用例不变）。

### 6.2 ChatGPT 解析器

`test_chatgpt.py`：

- 合成 `conversations.json` 含一条 conversation、5 个 mapping 节点（含一条编辑分支）→ 主链取 3 条（user/assistant/user），`turns_total == 3`。
- system / tool role 节点跳过；`metadata.skipped_role_count` 正确。
- `content_type == "multimodal_text"` 的混合 part → str 部分拼接保留；非 str 部分被 `json.dumps`；`metadata.non_text_content_type == "multimodal_text"`。
- 空白消息（`parts == [""]`）丢弃。
- `source_id` 跨两次解析稳定（同输入产同 id）。
- 缺 `current_node` / `mapping` → `ParseError`，message 标明字段缺失。

### 6.3 Claude 解析器

`test_claude.py`：

- `chat_messages` 按 `created_at` 升序排序后映射成 `ParsedTurn`；乱序输入应自动排序。
- `sender == "human"` → `role == "user"`；`sender == "assistant"` → `role == "assistant"`；未知 sender 丢弃并计数。
- 空 `text` + 非空 `attachments` → `content == "[attached N item(s)]"`；`refs` 列表正确。
- `source_id` 稳定性。

### 6.4 Fixtures

- `tests/fixtures/chatgpt/minimal_export.zip`：内含合成 `conversations.json`（2 conversations）+ 占位 `user.json` + `chat.html` 头。
- `tests/fixtures/chatgpt/tree_branch.json`：单独 conversations.json，含分支结构。
- `tests/fixtures/claude/minimal_export.zip`：内含合成 `conversations.json`（2 conversations）+ 占位 `users.json`。
- `tests/fixtures/claude/with_attachment.json`：含 attachment / files 字段的样本。

所有 fixture 合成，无真实账号信息，文件头注释标明。

### 6.5 DB 集成

`test_import_cmd_chatgpt.py` / `test_import_cmd_claude.py`：

- 单 conversation 导入 → `RawEvidence` 1 条、`SourceEvent` = turn 数、`MemoryItem` 1 条；`source_event_ids` 长度匹配。
- 同 export 重复导入（同 cutoff）→ 三表行数不变；`re_skipped_same_cutoff == conversations_total`；`se_upserted == turns_total`；`mi_upserted == conversations_total`。
- 不同 `--export-date` 重导 → `RawEvidence` 行数翻倍（per conv per cutoff 各一）；`SourceEvent` / `MemoryItem` 行数不变；`raw_evidence_ids` 与 `source_event_ids` 列表累积去重。
- 跨 conversation：两条 conversation → 两条独立 `MemoryItem`；turn `source_id` 不串。
- ChatGPT 同步 `metadata.platform_export_create_time` / `update_time` 写入 `MemoryItem.metadata`。
- 大 conversation（payload > 64KB）→ `RawEvidence.raw_body is None`，`raw_ref` 非空，磁盘文件存在。
- `--export-date` 与 zip mtime 共存时 CLI override 胜出。

### 6.6 CLI 子命令

`test_import_cmd_v02.py` 扩展：

- `pce-import chatgpt --file minimal_export.zip --dry-run` 输出 summary 不写表。
- `pce-import claude --file minimal_export.zip` 正常写表。
- 无子命令 + `--file minimal_export.zip`（chatgpt 形态）→ 自动推断 chatgpt；歧义 zip → 退出码非 0 + stderr 提示需显式子命令。
- 缺省 `--file` → 扫描 `data/imports/<source_system>/`（fixture root via `tmp_path`）。

## 7. Phased Execution

1. **Phase A — writer 抽出 + gemini-web 回归**：迁移 `_write_activity_batch` 到 `v02_writer.py`；`import_gemini_web` 改造；§6.1 + 现有 step-2 测试通过。
2. **Phase B — zip_utils 抽出**：`gemini_web._load_export_from_zip` 重构；现有测试通过。
3. **Phase C — ChatGPT 解析器**：`chatgpt.py` + `test_chatgpt.py` 通过。
4. **Phase D — Claude 解析器**：`claude.py` + `test_claude.py` 通过。
5. **Phase E — CLI 子命令 + 集成测试**：§6.5 / §6.6 通过。
6. **Phase F — 真实导出验证**：用户在 `data/imports/chatgpt/` / `data/imports/claude/` 放入真实导出；本地跑 `pce-import` 验证 DoD #1–4。

Phase A 是其他 phase 的前置；B–D 可在 A 后并行。

## 8. Constraints & Invariants

- `ParsedConversationV2.raw_payload` 序列化必须 `sort_keys=True`，保证 conversation-level checksum 跨次导出稳定（即便 checksum 不再唯一，content 查询仍受益）。
- ChatGPT mapping 树主链选取规则不得在 v0.2 内变更（始终 `current_node` 回溯）；变更需进入 deviation。
- Claude `chat_messages` 必须按 `created_at` 排序后才能落库；输入序谨慎对待。
- 任何 turn 的 `role` 必须严格 `"user"` / `"assistant"`；其他 role 一律跳过+计数，不映射。
- ChatGPT/Claude 的 conversation 标题来自源平台，不二次截断或润色；空字符串 → `None`。
- `MemoryItem.source_event_ids` 顺序与 `ParsedConversationV2.turns` 顺序一致；step-4 详情 API 依赖该顺序。
  - 实现层强制：去重合并由 `_append_unique_preserve_order`（应用层）完成，**严禁**使用 `array(SELECT DISTINCT unnest(...))` 之类无序 SQL；§4.1 已规定流程。
  - 同条 conversation 跨次导入时，新增 turn（极少见但理论可能：源平台增量补齐）追加到尾部；已有 turn 顺序保持。
  - `raw_evidence_ids` 同样保持原顺序 + 末尾追加；语义上多 cutoff 快照按观察时序排列。

## 9. Protocol & API Impact

- CLI `pce-import` 入参形态从单层 flag → 子命令 + flag。脚本调用方需调整。
- `WRITE_CONTRACT.md`（step-5 起草）不在本步骤管辖；CLI 是本地用户操作，与远程写入端点独立。
- 读 API 仍指向 v0.1 表，未受本步骤影响。

## 10. Open Risks

- **ChatGPT export schema 漂移**：OpenAI 不公布稳定 schema 文档。`content_type` 可能新增未知值；§4.8 的兜底（unknown → `non_text_content_type_unknown=true` + json.dumps）保证不丢失，但可能影响搜索质量。Test plan §6.2 加一条 unknown content_type 的 fixture 显式验证。
- **Claude export schema 漂移**：Anthropic 已观察到 schema 演化（`sender` 字段值集变化）；同上策略，未知 sender 跳过+计数，不阻断。
- **大 conversation payload**：ChatGPT 长对话 `conversations.json` 中单条 conversation 可达数 MB；`write_raw` 自动走 `raw_ref` 落盘。需 §6.5 显式覆盖一条 > 64KB 用例。
- **ChatGPT branch 信息丢失**：仅取主链等价于丢弃用户的 regenerate / edit 历史。v0.2 内可接受（无消费方），但需在 `MemoryItem.metadata` 中记录 `branch_count`（mapping 节点数 - 主链节点数），便于未来恢复。
- **tree 回溯出现 cycle / orphan**：极端损坏导出可能让 `current_node` 回溯成环或断链。解析器需主动检测：节点访问加 `visited` set；遇 cycle 抛 `ParseError`；遇 `parent` 指向不存在节点抛 `ParseError`。§6.2 加破坏样本测试。
- **`MemoryItem.content` 过长**：长 conversation 拼接后单字段可能数 MB；Postgres `TEXT` 无硬上限但全文索引（step-4）性能会受影响。本步骤不截断，让 step-4 决定是否在 search index 层做 chunking。

## 11. Step DoD Closure Map

1. conversation → 多 `conversation_turn` SourceEvent + 一 `MemoryItem` → §4.4 + §6.5。
2. `evidence_cutoff_date` 取自导出时间 + 缺失原因 → §4.5 + §6.5。
3. 同 `(source_system, conv_source_id)` 多导幂等 + 快照 → §4.4 + §6.5。
4. 三平台共享 `MemoryItem` schema → §4.4 与 step-2 §4.3 比对一致；仅 `SourceEvent.kind` / metadata 与 importer 不同。

实际完成状态以 PR / commit 与对应测试通过情况为准。

## 12. Deviations

无新增 deviation。共享 writer 抽出属于 step-3 自身工作范围（OVERVIEW 未禁止），不视为 step-2 设计变更。
