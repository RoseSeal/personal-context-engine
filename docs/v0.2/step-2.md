---
step: step-2
title: Gemini Web activity 粒度修正与重导
version: v0.2
status: active
last_updated: 2026-05-21
derives_from: ./OVERVIEW.md#step-2--gemini-web-activity-粒度修正与重导
---

> 执行状态：completed

# step-2 — Gemini Web activity 粒度修正与重导

## 1. Step Anchor

锁定自 `docs/v0.2/OVERVIEW.md` 的 step-2 条目，原文不复述。

- **Objective:** 修正 `gemini_web` importer 输出到 v0.2 schema；Takeout HTML 的每个 activity 落到独立 `gemini_activity` `SourceEvent` 与 `MemoryItem`；通过重导回收 v0.1 已导入的 Gemini Web 数据。
- **DoD anchors:**
  1. 每条 Takeout activity 落到一条 `RawEvidence` + 一条 `gemini_activity` `SourceEvent` + 一条独立 `MemoryItem`，不再合成"伪 conversation"。
  2. `MemoryItem.title` 取 user prompt 首行截断；无可用 prompt 时显式留 `null`。
  3. `evidence_cutoff_date` 取自 Takeout 导出时间标记；无可解析时间时落 `null` 并在 `RawEvidence.metadata` 中记录原因。
  4. 同一 `(gemini_web, activity_id)` 重复导入幂等：`RawEvidence` 按 `evidence_cutoff_date` 保留快照，`SourceEvent` / `MemoryItem` upsert 到最新一份 raw。
  5. v0.1 已导入的真实 Gemini Web 导出重导后，新 schema 中 `MemoryItem` 条目数 ≥ v0.1 `Conversation` 条目数。
- **Scope ceiling:** 不接 ChatGPT / Claude；不动 API 与 Console 契约；不引入将多个 activity 合并为 conversation 的启发式。

## 2. Current State

step-1 已落地的 v0.2 设施（本步骤可直接引用）：

- 模型：`app/models/raw_evidence.py` / `source_event.py` / `memory_item.py`。
- 工具：`app/storage/raw_ref.write_raw(*, source_system, payload: bytes, raw_format, extension=None, root=None) -> RawBlob` 与 `read_raw(blob, *, root=None) -> bytes`；`RawBlob` 含 `raw_body` / `raw_ref` / `is_reference_only` / `size_bytes` / `checksum` / `raw_format`。
- 推荐枚举：`app/ingest/enums.py`（含 `RECOMMENDED_SOURCE_EVENT_KINDS` 含 `gemini_activity`）。
- 写入门禁：`app/db/legacy_guard.LegacyTableWriteError` 拦截一切对 v0.1 三表的写入；当前 `pce-import` CLI 因此无法导入新数据，直到本步骤完成。

现存 Gemini Web 解析器（`app/ingest/gemini_web.py`）：

- `GeminiWebParser.parse(path) -> ParseResult` 已具备 zip / dir / html / json 多入口加载与 Takeout HTML 解析逻辑（`_TakeoutHtmlTreeParser`、`_parse_activity_node`、`_parse_activity_user_content`、`_find_activity_timestamp`、`_activity_assets`、`_parse_activity_timestamp` 等）。
- 但 `_parse_takeout_html` 当前把每个 activity 包成 `ParsedConversation` + 两条 `ParsedMessage`，源 ID 用 `gemini_web:activity:<hash>` 伪装为 conversation——本步骤要扭转的就是这层包装。
- JSON 分支（`_parse_conversation` / `_parse_message`）建立在"Gemini 提供 conversation-level JSON"假设上，但 Google Takeout 实际不输出该格式；该分支无真实数据验证。

现存 CLI：`app/cli/import_cmd.py` 直接写 v0.1 三表，从 step-1 起触发 `LegacyTableWriteError`，必须本步骤改写。

## 3. Scope Classification

| 项 | 分类 | 触发条件 / 下一处理点 |
|---|---|---|
| ChatGPT / Claude importer | deferred | step-3 |
| Memory / Timeline / Search API | deferred | step-4 |
| Topic 标注 (`MemoryItem.topic_ids` 写入) | deferred | step-6 |
| v0.1 三表数据物理 drop | deferred | v0.3 |
| 真正 multi-turn Gemini Web conversation JSON 支持 | not doing | Google Takeout 未提供该格式；如未来出现新导出形态再开 step |
| 多 activity 合并为 conversation 启发式 | not doing | 与 OVERVIEW scope ceiling 一致 |
| Account-label 模型层一等公民化 | deferred | v0.3+；本步骤继续沿用 v0.1 风格把 account 注入 `source_id` 作用域与 metadata |

## 4. Design Decisions

### 4.1 Importer 输出粒度从 ParsedConversation 切到 ParsedActivity

在 `app/ingest/base.py` 中新增中间数据类 `ParsedActivity`，替代 HTML 分支的 `ParsedConversation` 输出：

```python
@dataclass(frozen=True)
class ParsedActivity:
    source_id: str              # 稳定 hash；同一 activity 跨次导出保持一致
    occurred_at: datetime       # activity 时间戳；UTC
    user_content: str           # user prompt 正文（已剥 Prompted 前缀、attachment 行等）
    assistant_content: str | None  # 助手响应；可为空（纯生成图等）
    raw_html_fragment: bytes    # outer-cell 子树序列化后的 HTML 字节串
    attachments: list[str]      # 资源 href / src（保持去重顺序）
    generated_image_count: int
    attached_file_count: int
    metadata: dict[str, Any]    # account_label、export_format 等 importer 期望保留的字段
```

`ParsedConversation` / `ParsedMessage` 在 HTML 分支不再产出；JSON 分支整段移除（见 §4.7）。

`GeminiWebParser.parse()` 返回结构改为：

```python
@dataclass(frozen=True)
class GeminiWebParseResult:
    activities: list[ParsedActivity]
    source_filename: str
    export_cutoff: datetime | None   # 解析得到的导出日期
    cutoff_source: str               # 'manifest' / 'zip_mtime' / 'cli_override' / 'unknown'
```

旧 `ParseResult` 保留供其他 importer 沿用（v0.2 范围内不删除，step-3 决定是否复用或共建新基类）。

### 4.2 `source_id` 稳定哈希策略

`source_id = sha256(canonical(activity)).hexdigest()[:32]`，其中 `canonical(activity)` 由以下字段顺序拼接：

1. `occurred_at.isoformat()`（UTC，含时区偏移）
2. `user_content` 原始字符串（未截断）
3. `assistant_content` 原始字符串（`None` → 空串）
4. `\n`.join(`attachments`)

不纳入：`evidence_cutoff_date`（每次导出会变）、`metadata`、HTML 片段（同一 activity 不同导出可能 HTML 模板有细微变化）。

如启用 `account_label`，最终 `source_id` 前缀化为 `account:{label}:{hash[:32]}`，与 v0.1 命名风格保持一致。`source_system` 始终为 `gemini_web`。

### 4.3 三层落库映射

每条 `ParsedActivity` 写入三条记录：

#### `RawEvidence`

| 字段 | 取值 |
|---|---|
| `id` | UUIDv7（或与现 CLI 一致的 `uuid4`，应用层生成） |
| `source_type` | `"ai_conversation"` |
| `source_system` | `"gemini_web"` |
| `source_id` | `ParsedActivity.source_id` |
| `conversation_kind` | `"chat_product"` |
| `occurred_at` | `ParsedActivity.occurred_at` |
| `captured_at` | DB `now()` |
| `evidence_cutoff_date` | `GeminiWebParseResult.export_cutoff` |
| `raw_format` | `"html"` |
| `raw_body` / `raw_ref` | 由 `write_raw(source_system="gemini_web", payload=raw_html_fragment, raw_format="html", extension="html")` 返回的 `RawBlob` 决定 |
| `is_reference_only` | `RawBlob.is_reference_only` |
| `size_bytes` | `RawBlob.size_bytes` |
| `checksum` | `RawBlob.checksum` |
| `schema_version` | `"v0.2"` |
| `privacy_class` | `"personal"`（默认；不在本步骤暴露 CLI override） |
| `consent_scope` | `None` |
| `metadata` | `{"export_format": "google_takeout_html", "account_label": label?, "cutoff_source": ParseResult.cutoff_source, "cutoff_date_missing_reason": str?}` |

#### `SourceEvent`

| 字段 | 取值 |
|---|---|
| `id` | UUIDv7 |
| `raw_evidence_ids` | `[<re_id>]` |
| `kind` | `"gemini_activity"` |
| `source_system` / `source_id` | 同上 |
| `actor` | `account_label` 或 `None` |
| `project` | `None` |
| `topic_ids` | `[]`（step-6 写入） |
| `occurred_at` | `ParsedActivity.occurred_at` |
| `captured_at` | DB `now()` |
| `summary` | `f"{user_content[:200]}\n→\n{assistant_content[:200]}"`（实现细节见 §4.6） |
| `entities` | `[]` |
| `refs` | `[{"type": "attachment", "href": h} for h in attachments]` |
| `metadata` | `{"generated_image_count": n, "attached_file_count": n, "account_label": label?}` |

#### `MemoryItem`

| 字段 | 取值 |
|---|---|
| `id` | UUIDv7 |
| `raw_evidence_ids` | `[<re_id>]` |
| `source_event_ids` | `[<se_id>]` |
| `memory_type` | `"conversation"` |
| `source_system` / `source_id` | 同上 |
| `title` | `_extract_title(user_content)`：剥首行至换行；strip；截至 80 字符；空则 `None` |
| `content` | `f"### user\n{user_content}\n\n### assistant\n{assistant_content or ''}"`（保留原文，供 step-4 全文检索） |
| `summary` | 同 `SourceEvent.summary` |
| `topic_ids` | `[]` |
| `project_ids` | `[]` |
| `importance` | `None` |
| `privacy_class` | `"personal"` |
| `evidence_cutoff_date` | `RawEvidence.evidence_cutoff_date` |
| `occurred_at` | `ParsedActivity.occurred_at` |
| `created_at` / `updated_at` | DB `now()`；upsert 时 `updated_at` 显式 = `now()` |
| `metadata` | `{"account_label": label?, "generated_image_count": n, "attachments": [...]}` |

### 4.4 `evidence_cutoff_date` 提取策略

按下述顺序，首个成功命中即采纳。`cutoff_source` 枚举：`cli_override` / `filename` / `manifest` / `zip_mtime` / `unknown`。

1. **CLI override**：`pce-import --export-date YYYY-MM-DD`；用户显式指定时无条件覆盖。`cutoff_source = "cli_override"`。
2. **Filename pattern**：Google Takeout zip 的事实命名是 `takeout-YYYYMMDD[THHMMSSZ][-NNN].zip`。在输入是 zip 文件、或目录内存在唯一一份匹配该模式的 zip 时，对 `Path.name` 套用正则 `r"^takeout-(?P<date>\d{8})(?:T(?P<time>\d{6})Z)?(?:-\d+)?\.zip$"`；命中后解析为 UTC datetime（无 `T...Z` 部分时定为当日 `00:00:00 UTC`）。`cutoff_source = "filename"`。该分支比 manifest 更可靠且不依赖文案，故置于 manifest 之前。
3. **Takeout `archive_browser.html` 解析**：若 zip / 目录含 `Takeout/archive_browser.html`，扫描其中匹配 `r"Archive created[:：]\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2})"` 的首条；解析为日期；时间分量定为该日 `00:00:00 UTC`。`cutoff_source = "manifest"`。
4. **Zip 文件 mtime**：当输入是 zip 文件时取其 `Path.stat().st_mtime`，转 UTC。`cutoff_source = "zip_mtime"`。
5. **Fallback**：`None`，`cutoff_source = "unknown"`，`RawEvidence.metadata.cutoff_date_missing_reason = "no_filename_match_no_manifest_no_zip_mtime"`。

目录输入且无 manifest 时不使用目录 mtime（目录 mtime 与用户行为耦合太弱，易误导）。Filename 分支在目录输入下仅在目录内存在恰好一份 takeout zip 时生效；多份冲突时回退到下一级，并在 `RawEvidence.metadata.cutoff_source_notes` 记录冲突文件名列表，避免猜测。

### 4.5 重复导入幂等流程

snapshot 语义：**`RawEvidence` 行按 `(source_system, source_id, evidence_cutoff_date)` 三元组唯一**，同 activity 跨不同 cutoff 保留多行；`SourceEvent` / `MemoryItem` 每个 `(source_system, source_id)` 保持单行，随时间累积 `raw_evidence_ids`。`checksum` 不再承担唯一性约束（见 §12 deviation 与 step-2 附带的 migration 0004），改为非唯一索引，仅服务于跨源内容查询场景。

CLI 对每条 activity 按以下顺序处理：

1. 序列化 activity HTML 片段 → `payload: bytes`，调用 `write_raw(...)` 拿到 `RawBlob`（磁盘侧仍按内容寻址；同 checksum 的 ref 文件天然复用）。
2. 按 `(source_system, source_id, evidence_cutoff_date)` 查 `raw_evidence` 是否已存在：
   - 命中 → 视为同一 cutoff 窗口内的重复运行，跳过 `RawEvidence` 插入；记下既有 `re_id` 供下游 upsert 使用；汇总计入 `raw_evidence_skipped_same_cutoff`。
   - 未命中 → 进入下一步。注意当 `evidence_cutoff_date IS NULL` 时由 step-1 的 partial unique `uq_raw_evidence_system_id_null_cutoff` 接管，语义一致。
3. 插入新 `RawEvidence` 行，`checksum = RawBlob.checksum`、其余字段按 §4.3 填。同 activity 跨 cutoff 因此天然累积多行。
4. `SourceEvent` 按 `(source_system, source_id)` upsert（`ON CONFLICT ... DO UPDATE`）：`raw_evidence_ids` 去重追加 `<re_id>`、`captured_at = now()`、`occurred_at` / `summary` / `refs` / `metadata` 等字段刷新到最新 activity 值。
5. `MemoryItem` 按 `(source_system, source_id)` upsert：`raw_evidence_ids` 与 `source_event_ids` 各自去重追加；`evidence_cutoff_date = GREATEST(existing, new)`（`NULL` 视为最小，避免最新观察被旧 NULL 覆盖）；`updated_at = now()`；其余字段刷新到最新 activity 值。

PostgreSQL `ON CONFLICT` 在事务内执行；单 activity 三层写入包在同一 `Session.begin()`，失败回滚。批量提交粒度：每 N 条 activity（默认 N=100）一次 `commit()`，可由 CLI flag 调。

附带 Alembic migration `0004_relax_raw_evidence_checksum_unique.py`：

```
revision = "0004"
down_revision = "0003"
```

`upgrade()`：

1. `op.drop_constraint("uq_raw_evidence_checksum", "raw_evidence", type_="unique")`。
2. `op.create_index("ix_raw_evidence_checksum", "raw_evidence", ["checksum"])`。

`downgrade()` 反向操作。该 migration 与 step-2 一起合入；不视为 step-1 修正，而是 v0.2 周期内的演进，详见 §12。

### 4.6 Summary / Title 截断细节

- `title`：`user_content.splitlines()[0].strip()`；若结果为空字符串，沿用空 splitlines 兜底为整段 strip；最终再为空则 `None`。截至 80 个 Unicode codepoint（不是字节）。
- `summary`：`{user_head}\n→\n{assistant_head}`；`user_head = user_content[:200]`；`assistant_head = (assistant_content or "")[:200]`；若 assistant_head 为空，`summary` 退化为 `user_head`。

截断均使用 Python str 切片（codepoint 级），不处理多字节边界（v0.2 验证够用；step-4 全文检索基于 `content` 字段，不依赖 `summary` 精度）。

### 4.7 解析器代码改造范围

`app/ingest/gemini_web.py` 内：

- **保留并复用**：
  - `_TakeoutHtmlTreeParser` / `_HtmlNode`
  - `_select_zip_member` / `_select_directory_export_file` / `_load_*`
  - `_find_activity_timestamp` / `_parse_activity_timestamp` / `_localized_timestamp_to_utc`
  - `_parse_activity_user_content` / `_generated_image_count` / `_activity_assets`
- **改造**：
  - `parse()` 签名与返回类型按 §4.1 更新为 `GeminiWebParseResult`。
  - `_parse_takeout_html` 改为返回 `list[ParsedActivity]`；新增方法 `_serialize_activity_fragment(node) -> bytes`（用现有 `_TakeoutHtmlTreeParser` 节点的 `text_content()` 不可逆，需补一个简易 HTML 重序列化：对 `outer-cell` 子树按标签 / 属性 / 文本回写为 UTF-8 字节串；目的是同一 activity 跨次导出 checksum 稳定）。
  - 新增 `_extract_export_cutoff(zip_or_dir_path)` 按 §4.4 顺序返回 `(datetime | None, cutoff_source)`。
- **删除**：
  - `_extract_conversations` / `_parse_conversation` / `_parse_message` / `_parse_role` / `_parse_content` / `_parse_timestamp` / `_conversation_started_at` / `_conversation_updated_at` / `_synthetic_conversation_id` / `_synthetic_activity_conversation_id` / `_scoped_source_id` / `_account_metadata`（最后两个的语义被 §4.2 的 `source_id` 策略接管，由调用方而非 Parser 内部完成）。
  - JSON 分支整体移除：`_load_export` 收到 `.json` 时抛 `ParseError("gemini_web JSON export is not supported in v0.2; Google Takeout produces HTML only")`。

序列化器（`_serialize_activity_fragment`）行为：深度优先遍历 `_HtmlNode`，输出 `<tag attr="val">...</tag>`；属性按 key 排序确保稳定；自闭合标签 `br/img/meta/link/input` 输出 `<tag .../>`；文本内容直接拼入；编码 UTF-8。属性 escape 仅处理 `& < > "`，不做完整 HTML escape（v0.2 内可接受；step-4 不展示该字段，只用作 raw payload）。

### 4.8 CLI 改造

`app/cli/import_cmd.py` 重写：

- 入口函数签名：
  ```python
  def import_gemini_web(
      path: Path,
      *,
      db_url: str | None = None,
      dry_run: bool = False,
      account_label: str | None = None,
      export_date: date | None = None,
      batch_size: int = 100,
  ) -> ImportSummaryV2: ...
  ```
- `ImportSummaryV2`：
  ```python
  @dataclass(frozen=True)
  class ImportSummaryV2:
      source_filename: str
      cutoff_source: str  # cli_override | filename | manifest | zip_mtime | unknown
      evidence_cutoff_date: datetime | None
      activities_total: int
      raw_evidence_created: int
      raw_evidence_skipped_same_cutoff: int
      source_events_upserted: int
      memory_items_upserted: int
      dry_run: bool
  ```
- argparse 新增：`--export-date` (ISO 日期)、`--batch-size`；保留 `--file` / `--dry-run` / `--account-label`。
- 默认扫描路径：当 `--file` 缺失时，扫描 `data/imports/gemini_web/` 下所有 `*.zip` 与目录（非 zip 文件按目录处理）；每个独立 import 输出一份 `ImportSummaryV2`。CLI 顺序处理，不并发。
- 删除现存对 `RawArchiveItem` / `Conversation` / `MessageRecord` 的所有 import 语句与写入语句；现有 `import_gemini_web_file` 与 `ImportSummary` 删除。

### 4.9 v0.1 backup 数据的处置

step-2 不读取也不修改 v0.1 三表的现有数据。重导依赖用户把原始 Takeout 文件放入 `data/imports/gemini_web/`；OVERVIEW §5 已明确。本步骤不实现"从 `raw_archive_items.payload` 回放重导"的捷径——理由：

- payload 已是解析前的 zip/HTML，但当时记录的 `checksum` 是文件级而非 activity 级，无法直接复用为 v0.2 `RawEvidence.checksum`。
- 引入回放逻辑会让 v0.1 表事实上未只读，违反 step-1 写入门禁的设计意图。

后果：用户在 step-2 落地后必须重新把原始导出文件放到 `data/imports/gemini_web/`。`pce-import` 完成前 v0.1 数据仍可通过保留的旧只读 API 查阅；step-4 起新 API 上线后旧 API 归档。

## 5. File & Module Impact

新建：

- `backend/alembic/versions/0004_relax_raw_evidence_checksum_unique.py`（见 §4.5 与 §12 D-1）
- `backend/tests/ingest/test_gemini_web_v02.py`
- `backend/tests/cli/__init__.py`（若不存在）
- `backend/tests/cli/test_import_cmd_v02.py`
- `backend/tests/fixtures/takeout/`（样本片段，见 §6.4）

修改：

- `backend/app/ingest/base.py` — 新增 `ParsedActivity` dataclass；保留 `ParsedConversation` / `ParsedMessage` 与 `ParseError` 不动。
- `backend/app/ingest/gemini_web.py` — 按 §4.7 改造与删减；导出新 `GeminiWebParseResult`、新 `parse()` 行为。
- `backend/app/cli/import_cmd.py` — 全量重写；entry point 名称 `pce-import` 保持。
- `backend/app/cli/__init__.py` — 若有 re-export 同步调整。
- `backend/tests/ingest/test_gemini_web.py` — 旧用例（写 v0.1 表的）删除或迁移到 `test_gemini_web_v02.py`；HTML 解析器层（不触表）的纯解析用例保留。
- `backend/tests/test_import_pipeline.py` — 整文件删除（step-1 已 skip；step-2 起由 `test_import_cmd_v02.py` 接替）。
- `backend/pyproject.toml` 中 `pce-import` console script 指向若有调整需同步（保持 `app.cli.import_cmd:main`）。
- 项目根级 `.gitignore` 追加 `data/`（若尚未追加；step-1 计划已提及但未必落地，本步骤兜底）。

不动：

- `app/models/*`（step-1 已定型）。
- `app/storage/raw_ref.py` / `app/db/legacy_guard.py` / `app/db/session.py`（step-1 已稳定）。
- `app/api/*`（读路径不在本步骤范围；旧 `/conversations` 等读 v0.1 表的端点继续可工作直到 step-4 替换）。

## 6. Test Plan

### 6.1 解析器纯单元

`test_gemini_web_v02.py::TestParserHtml`：

- 单 activity HTML 片段（无附件）→ `ParsedActivity` 各字段正确；`source_id` 在两次解析中稳定相等。
- 含 `Attached N files` / `M generated images` 行 → `attached_file_count` / `generated_image_count` 正确；这些行不进 `user_content`。
- 缺 assistant 响应（纯生成图）→ `assistant_content is None`；`generated_image_count > 0`。
- 时间戳解析覆盖中文 `YYYY年MM月DD日 HH:MM:SS GMT±HH:MM` 与英文 `Month DD, YYYY, HH:MM:SS [AM|PM] GMT±HH:MM` 两种 fixture。
- JSON 输入 → `ParseError`，message 含 `"v0.2"`。

### 6.2 序列化稳定性

`test_gemini_web_v02.py::TestSerializer`：

- 同一 `outer-cell` 节点两次序列化字节完全一致。
- 属性顺序差异的两个等价节点序列化后字节一致（属性按 key 排序）。
- 序列化结果送入 `write_raw(...)` 后，两次得到的 `RawBlob.checksum` 相等。

### 6.3 Export cutoff 提取

`test_gemini_web_v02.py::TestCutoff`，覆盖 §4.4 五级 fallback：

- 文件名匹配 `takeout-20260515T120000Z-001.zip` → `cutoff_source == "filename"`；datetime 解析为 `2026-05-15 12:00:00 UTC`。
- 文件名匹配仅日期形式 `takeout-20260515-001.zip` → `cutoff_source == "filename"`；datetime 解析为 `2026-05-15 00:00:00 UTC`。
- 文件名不匹配模式 + 含 `archive_browser.html` 的 zip → `cutoff_source == "manifest"`；日期匹配 manifest。
- 文件名不匹配 + 不含 manifest 的 zip → `cutoff_source == "zip_mtime"`；与 `os.stat().st_mtime` 一致（容忍秒级）。
- 目录输入：内含恰好一份匹配命名的 takeout zip → `cutoff_source == "filename"`；含两份冲突命名 → 回退到 manifest / mtime / unknown，并 `metadata.cutoff_source_notes` 记录冲突文件名。
- 目录输入无 manifest 且无 takeout zip → `cutoff_source == "unknown"`；返回 `None`。
- CLI 传 `--export-date 2026-05-01` 时覆盖一切；`cutoff_source == "cli_override"`。

### 6.4 测试 fixture

`tests/fixtures/takeout/`：

- `minimal_html_activity.html`：单 activity 完整 HTML 片段（含 outer-cell、content-cell、timestamp）。
- `takeout-20260515T120000Z-001.zip`：含 `Takeout/My Activity/Gemini Apps/My Activity.html` + `Takeout/archive_browser.html`；用于 filename 分支 + manifest 分支并存的优先级测试。
- `manifest_only_takeout.zip`：文件名不匹配模式，含 `archive_browser.html`。
- `no_manifest_takeout.zip`：文件名不匹配模式，仅 My Activity.html，无 archive_browser.html。
- `english_timestamp_activity.html` / `chinese_timestamp_activity.html`：两种时间戳格式。

体量控制：每个 fixture < 20KB；内容用合成数据（不含真实账号信息），文件头注释标明合成性质。

### 6.5 数据库层 ingest 集成（pytest + 真实 Postgres）

`test_import_cmd_v02.py::TestIngest`，使用 step-1 已建立的 conftest fixture（提供干净数据库 + session）：

- 单 activity zip → 三表各插入 1 条；三条记录 `(source_system, source_id)` 一致；`RawEvidence.raw_format == "html"`；当 fragment ≤ 64KB 时 `raw_body` 非空、`raw_ref` 为 `None`。
- 同一 zip + 同一 `--export-date` 重复导入 → `raw_evidence_skipped_same_cutoff == activities_total`；三表行数不变；`source_events_upserted` 与 `memory_items_upserted` 计入但 DB 行数不变。
- 不同 `--export-date` 重新导入同一 zip → `RawEvidence` 行数翻倍（同 `(source_system, source_id)` 下两条 cutoff 不同的快照并存）；`SourceEvent` / `MemoryItem` 行数不变，但 `raw_evidence_ids` 列表已追加新 re_id；`MemoryItem.evidence_cutoff_date` 更新为 `GREATEST(existing, new)`。
- 不同 `--export-date` 重导且其中一次 cutoff 为 `NULL` → 由 `uq_raw_evidence_system_id_null_cutoff` 与 `uq_raw_evidence_system_id_cutoff` 两条 partial unique 分别约束，互不影响；`MemoryItem.evidence_cutoff_date` 不被 `NULL` 覆盖。
- 同一 `--export-date` 跑两次但 payload 字节相同 → checksum 字段相等且共存，不再触发 UNIQUE 拒绝（验证 migration 0004 已生效）。
- 两个不同 activity → `RawEvidence` 两条、`SourceEvent` 两条、`MemoryItem` 两条；各 `source_id` 互不相等。
- 大 activity（伪造 > 64KB HTML 片段）→ `RawEvidence.raw_body is None`，`raw_ref` 非空，磁盘文件存在于 `tmp_path / "raw_ref" / "gemini_web" / <prefix> / <sha256>.html`；`read_raw` 可还原原 bytes。
- `account_label="personal"` → `source_id` 前缀含 `account:personal:`；三表 metadata 含 `account_label`。
- 纯生成图 activity（无 assistant_content）→ `MemoryItem.content` 末尾 assistant 段为空；`title` 取 user prompt 首行。

### 6.6 CLI 端到端

`test_import_cmd_v02.py::TestCli`，使用 `tests/fixtures/takeout/` 与 monkey-patched `Settings.raw_ref_root` 指向 `tmp_path`：

- `pce-import --file minimal_takeout.zip --dry-run` → 不写表，summary `dry_run=True`。
- `pce-import --file minimal_takeout.zip` → summary 正确；DB 状态符合 §6.5。
- 缺省 `--file` 时扫描 `data/imports/gemini_web/`（fixture root）→ 全部 zip / 目录被处理。
- 旧 CLI 参数 `--file path/to/json` → 退出码非 0；stderr 含 `"v0.2"`。

### 6.7 DoD 回归

补充一个集成测试 `test_redo_after_v01_data.py`：

- Pre-condition：DB 内有 v0.1 `Conversation` 行（用 `legacy_guard_disabled` fixture 直接插入，模拟 v0.1 已导入状态）。
- 运行 step-2 importer 重导同一原始 zip。
- 断言：`SELECT count(*) FROM memory_item WHERE source_system='gemini_web'` ≥ `SELECT count(*) FROM conversations WHERE platform='gemini_web'`（DoD #5 验证）。

## 7. Phased Execution

1. **Phase A — Parser 切粒度**：`ParsedActivity` 新增；HTML 解析路径输出 activity 列表；JSON 分支删除；序列化器实现；§6.1 / §6.2 / §6.4 测试通过。
2. **Phase B — Export cutoff 提取**：`_extract_export_cutoff` 实现 + CLI override 参数留口；§6.3 测试通过。
3. **Phase C — 写入层**：CLI 重写，连接 `write_raw` + 三表 upsert；事务边界与批量提交；§6.5 / §6.6 测试通过。
4. **Phase D — 重导回归**：§6.7 测试通过；运行真实 Gemini Web Takeout（用户提供）验证 DoD #5。

Phase A / B 可在不连接 DB 的情况下完成；Phase C 起依赖 step-1 已落地的 schema 与 raw_ref 工具。

## 8. Constraints & Invariants

- `source_id` 算法不得在 v0.2 内变更；变更等价于"丢失幂等性"，需进入 Active Deviations。
- 任何 `MemoryItem.content` 拼接不得包含 HTML/JS 字符 escape；它是原文搜索语料，UI 层（step-4）自行决定 Markdown / HTML 渲染策略。
- `title` 提取规则单线产出；不允许 importer-specific fallback（"如果空就用 'Gemini activity at <ts>'" 等启发式禁止——空就是 `None`）。
- `evidence_cutoff_date` 三层一致：写 `RawEvidence` 时填什么，对应 `MemoryItem.evidence_cutoff_date` 就同步刷新到那个值（取多条 raw 中的 `MAX`）。
- CLI 不得静默捕获 `LegacyTableWriteError`；任何这类异常必须冒泡为非零退出码，提示运行 step-2 后才能继续。

## 9. Protocol & API Impact

- 读 API（`/conversations` 等）继续读 v0.1 表，不受本步骤影响；step-4 替换。
- CLI `pce-import` 入参形态有破坏性变更：
  - 移除：JSON file 入口支持。
  - 新增：`--export-date` / `--batch-size`；缺省 `--file` 时扫描默认目录。
  - 返回 `ImportSummary` → `ImportSummaryV2`（含字段对外可见，下游脚本需同步）。
- `pyproject.toml` 中 `pce-tag` console script 不变。

## 10. Open Risks

- **`archive_browser.html` 字符串匹配脆弱**：Google 任意时点可能改文案。Manifest 解析失败时 fallback 到 zip mtime 是安全网；正则在 Phase B 单测覆盖一次匹配 + 一次不匹配。若日后频繁失配，应改成解析 manifest 的结构化字段（当前 manifest 暂无 JSON 形态）。
- **同 activity 不同 cutoff，payload 字节差异**：理论上同一 activity 在两次 Takeout 中 HTML 模板可能不同（attribute 顺序、空白）。序列化器对属性排序与文本保留一致后，预期同 activity 跨导出字节稳定；即便不稳定，§4.5 三元组 `(source_system, source_id, evidence_cutoff_date)` 仍是唯一性主轴：不同 cutoff 各占一行，与 checksum 是否相同无关。在 §6 测试中加一例伪造 HTML 字节差异 + 同 cutoff 的用例，确认仍被三元组拒绝（行数不变）。
- **大 zip 内存峰值**：当前实现把整个 HTML 加载到内存解析。`My Activity.html` 实际可达数百 MB。v0.2 范围内接受内存峰值代价，但 §6 应加一个 ~50MB fixture 验证不 OOM；超出则记入 v0.3 backlog（流式解析改造）。
- **`UUIDv7` 依赖**：若 Python 标准库版本不支持，落到 `uuid4` 即可；step-1 现 CLI 用 `uuid4`，保持一致更省心。建议本步骤直接用 `uuid4`，把 "UUIDv7" 从 step-1 plan 中降级为"应用层生成的字符串 ID"——已是 step-1 的实际选择，无 deviation。
- **Account label 进入 `source_id` 前缀**会导致同一原始 activity 在不同 `--account-label` 下生成不同 `MemoryItem`。这是 v0.1 既有行为的延续；面向 v0.3 引入 account 一等实体时需重构。当前不视为 risk，仅登记为兼容约束。

## 11. Step DoD Closure Map

本节是规划阶段的索引，不代表已完成状态。

1. activity → RawEvidence + SourceEvent + MemoryItem → §4.3 + §6.5 + §6.7。
2. title 取首行截断或 `null` → §4.6 + §6.5（纯生成图用例）。
3. `evidence_cutoff_date` 取自 Takeout 且缺失时 `null` + reason → §4.4 + §6.3。
4. 重复导入幂等（checksum + 三元组双层）→ §4.5 + §6.5。
5. 重导后 `MemoryItem` 条目数 ≥ v0.1 `Conversation` 条目数 → §6.7。

实际完成状态以 PR / commit 与对应测试通过情况为准。

## 12. Deviations

### D-1 放宽 `raw_evidence.checksum` 唯一约束

- **Affected body item:** OVERVIEW `docs/v0.2/OVERVIEW.md` §4.3 "幂等 key 与重复导入" 中"`checksum` 唯一负责内容级去重"的表述；以及 step-1 `docs/v0.2/step-1.md` §4.1 `raw_evidence` 表中的 `UNIQUE (checksum)` 约束。
- **Triggered by:** step-2。
- **Date:** 2026-05-21。
- **Reason:** `better-approach`。
- **Temporary handling:** step-2 附带 migration `0004_relax_raw_evidence_checksum_unique.py`：drop `uq_raw_evidence_checksum`，新建非唯一索引 `ix_raw_evidence_checksum`。`RawEvidence` 唯一性退到 `(source_system, source_id, evidence_cutoff_date)` 双 partial unique（step-1 已建），DoD #4 "按 cutoff 保留快照"得以真正成立——同 activity 跨次导出字节相同也能各占一行。
- **Canonical resolution:** v0.2 翻 `completed` 时，OVERVIEW §4.3 改写为"`(source_system, source_id, evidence_cutoff_date)` 是 `RawEvidence` 的唯一性主轴；`checksum` 为内容查询索引，不承担去重"；step-1.md §4.1 同步删除 `UNIQUE (checksum)`，保留 `ix_raw_evidence_checksum`。

对应条目已追加至 OVERVIEW `Appendix A — Active Deviations`。本步骤其他实现均在 OVERVIEW 当前正文范围内。

### D-2 `GeminiWebParseResult` 新增 `cutoff_meta: dict` 字段（better-approach）

**原因：** §4.4 要求"目录内多份冲突 takeout zip 时，在 `RawEvidence.metadata.cutoff_source_notes` 记录冲突文件名列表"。原 §4.1 定义的 `GeminiWebParseResult` 没有承载这类额外信息的字段。增加 `cutoff_meta: dict = field(default_factory=dict)` 字段，使冲突文件名列表（以及未来扩展字段）可由解析器传递给 CLI，CLI 再合并到 `RawEvidence.metadata`。

**影响：** 后续 importer（step-3）如需复用 `GeminiWebParseResult`，可同样通过 `cutoff_meta` 传递附加信息；与 step-3 的接口无冲突。

### D-3 `_load_export` JSON 分支：返回 `(None, name, "json")` 而非直接抛错（better-approach）

**原因：** step 计划说"`_load_export` 收到 `.json` 时抛 ParseError"，但直接在 `_load_export` 抛会破坏对目录和 zip 中内含 JSON 成员时的统一错误路径（`parse()` 层面统一检查 `source_format != "html"` 更清晰）。实现中 `_load_export` 对 JSON 路径返回 `(None, name, "json")`，`parse()` 随后统一抛 `ParseError("gemini_web JSON export is not supported in v0.2; Google Takeout produces HTML only")`。行为与 step 计划等价。

### D-4 `test_raw_evidence_duplicate_checksum_raises` 标记 skip（doc-code-inconsistency）

**原因：** migration 0004 放宽 checksum 唯一约束为非唯一索引，该测试已不再有效。测试标记 `@pytest.mark.skip`，并新增 `test_raw_evidence_duplicate_checksum_allowed_after_0004` 正向验证新行为。
