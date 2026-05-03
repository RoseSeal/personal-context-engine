---
step: step-2
title: Gemini Web 解析器与导入管道
last_updated: 2026-04-23
status: draft
source_overview: ./OVERVIEW.md
---

# step-2 — Gemini Web 解析器与导入管道

## 1. Anchored Step Entry

- **Objective:** 实现 Gemini Web 导出文件的解析器，将原始数据写入 RawArchiveItem 并标准化为 Conversation + MessageRecord，打通完整导入链路。
- **Input dependencies:** step-1（数据库与 Schema 就位）。
- **Deliverables:** Gemini Web 解析器模块，导入 CLI 命令，导入后三张表的记录可在数据库中查询。
- **Step DoD:**
  1. 至少一份真实 Gemini Web 导出文件可成功导入，不丢失 conversation 或消息。
  2. `RawArchiveItem.payload` 保留原始内容，未修改。
  3. `Conversation` 与 `MessageRecord` 关键字段（时间戳、role、content）有值，按标准化 Schema 填充。
  4. 重复导入同一文件不产生重复记录（幂等性）。
- **Scope ceiling:** 不实现其他平台解析器，不实现 API 展示端点，不实现 topic tagging。

本文件将 `./OVERVIEW.md` 中的 step-2 展开为实现级执行计划，不重定义 step 边界、DoD 或版本范围。

---

## 2. Current State

step-1 已完成（2026-04-23）。三张核心表（`raw_archive_items`、`conversations`、`message_records`）已通过 Alembic 迁移创建，幂等导入所需的约束（`checksum UNIQUE`、`UNIQUE (platform, source_conversation_id)`、`(conversation_id, source_message_id) WHERE source_message_id IS NOT NULL`）已就位。后端位于 `backend/`，依赖通过 `pyproject.toml` 管理，同步 SQLAlchemy 2.x 会话已配置。

step-2 的起点是：数据契约已稳定，数据库可连接，无任何业务逻辑或数据记录。

---

## 3. Scope and Non-Goals

### In Scope

- 解析 Google Takeout 导出的 Gemini Web 对话文件（JSON 格式，可能包装在 ZIP 中）。
- 将导出 JSON 内容写入 `RawArchiveItem.payload`（对 ZIP 输入为提取后的 JSON 对象，不归档 ZIP 容器），`source_type = "google_takeout"`，`platform = "gemini_web"`。
- 将每条对话标准化为 `Conversation` 记录，每条消息标准化为 `MessageRecord` 记录。
- 实现幂等导入：相同文件重复导入不产生重复记录。
- 实现 CLI 导入命令，接受文件路径，输出导入摘要。

### Deferred

- 其他平台解析器（ChatGPT、Claude Web 等）：延后至 v0.2+ 各自的 step 中新增，接口设计在本 step 中预留扩展点即可。
- `GET /conversations` 等 API 展示端点：延后至 step-3。
- Topic tagging：延后至 step-5。
- 消息级增量重导（当源文件更新时合并新消息）：延后至 v0.2+，当前仅实现 conversation 级别的跳过逻辑。

### Not Doing

- 向量化、embedding、任何语义处理：不在 v0.1 范围内。
- 原始数据的自动校验与格式修复：解析失败应快速失败并报告，不做静默修补。

---

## 4. Design Decisions

### 4.1 Import Entry Point：CLI 命令

step-2 的导入入口为 CLI 命令，不通过 HTTP 端点触发。理由：

- scope ceiling 明确不实现 API 展示端点；CLI 是最小依赖的批量导入路径。
- 导入操作是幂等批处理，无需 HTTP 开销。
- CLI 命令便于本地开发时直接与真实导出文件对接，符合"最短路径打通真实数据"原则。

CLI 使用 Python 标准库 `argparse`，通过 `pyproject.toml` 的 `[project.scripts]` 注册为 `pce-import` 命令，无需新增第三方依赖。

### 4.2 Module Layout

导入逻辑新增 `backend/app/ingest/` 模块，独立于 `app/api/`（展示层）与 `app/models/`（数据层）。

```
backend/app/ingest/
  __init__.py
  base.py         # 解析器共享数据类与抽象基类
  gemini_web.py   # GeminiWebParser 实现
backend/app/cli/
  __init__.py
  import_cmd.py   # CLI 命令逻辑（argparse + 调用 ingest pipeline）
```

`ingest/` 模块只负责将原始文件转换为 Python 数据结构，不直接持有数据库会话。数据库写入由导入管道函数（位于 `import_cmd.py` 或专用 `pipeline.py`）统一协调。这使解析器可独立测试，不依赖数据库连接。

### 4.3 Gemini Web 导出格式

> **实现前置条件：** 正式编写 `GeminiWebParser` 之前，需用一份真实的 Google Takeout Gemini 导出文件验证下方假定的 JSON 结构，以确认实际字段名。

**导出入口：** [takeout.google.com](https://takeout.google.com)，勾选 "Gemini Apps"，下载为 ZIP 压缩包。

**ZIP 内假定路径：**
```
Takeout/
  Gemini Apps/
    My Activity.json   （或类似路径，实际名称以解压后目录为准）
```

**JSON 顶层结构（假定为数组）：**
```json
[
  {
    "title": "对话标题",
    "time": "2024-01-15T10:30:00.000Z",
    "conversationId": "conversation-id-string",
    "messages": [
      {
        "author": "user",
        "content": [{"text": "用户输入"}],
        "timestamp": "2024-01-15T10:30:00.000Z"
      },
      {
        "author": "model",
        "content": [{"text": "模型回复"}],
        "timestamp": "2024-01-15T10:30:01.000Z"
      }
    ]
  }
]
```

**字段映射意图（字段名以实际导出为准）：**

| 导出字段（假定） | 映射目标 | 备注 |
|---|---|---|
| `conversationId` | `Conversation.source_conversation_id` | 若缺失，用对话内容哈希生成稳定代理 ID（见 §7） |
| `title` | `Conversation.title` | 允许 null |
| `time` / `createTime` | `Conversation.started_at` | 取最早时间戳 |
| 最晚消息时间戳 | `Conversation.updated_at` | 解析时计算 |
| `messages[i].author` | `MessageRecord.role` | `"user"` → `"user"`，`"model"` → `"assistant"` |
| `messages[i].content[].text` 拼接 | `MessageRecord.content` | 多段 text 按换行拼接 |
| `messages[i].timestamp` | `MessageRecord.timestamp` | 允许 null |
| 消息在 conversation 内的顺序索引 | `MessageRecord.source_message_id` | 若无原生消息 ID，用 `"{conv_id}:{index}"` 格式生成 |

**ZIP 处理策略：** CLI 同时接受 ZIP 文件路径与已解压的 JSON 文件路径。

- 若输入为 ZIP：按 Phase 1 格式验证后记录的固定 ZIP 内路径（例如 `Takeout/Gemini Apps/My Activity.json`）精确匹配目标文件；若匹配到零个或多个候选，报错终止，不静默选取。实际路径在 Phase 1 完成后补充到此处。
- `RawArchiveItem.payload` 归档**提取后的 JSON 内容**（解析为 Python 对象后写入 JSONB），不归档 ZIP 容器本身。ZIP 容器不进入原始归档层；若需保留 ZIP，由使用者在文件系统自行保管。

### 4.4 中间数据结构

解析器输出为标准化数据类，不依赖数据库 ORM：

```python
@dataclass
class ParsedMessage:
    source_message_id: str | None
    role: str                   # "user" | "assistant"
    content: str
    timestamp: datetime | None
    metadata: dict

@dataclass
class ParsedConversation:
    source_conversation_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None
    messages: list[ParsedMessage]
    metadata: dict

@dataclass
class ParseResult:
    conversations: list[ParsedConversation]
    raw_payload: list | dict    # 原始 JSON 根值，写入 RawArchiveItem.payload；顶层可为数组或对象
    source_filename: str
```

`GeminiWebParser` 只有一个公开方法：

```python
class GeminiWebParser:
    def parse(self, path: Path) -> ParseResult: ...
```

内部可拆分 `_load_json(path)` 和 `_parse_conversation(raw_conv)` 等私有方法，不对外暴露。

### 4.5 导入管道

以下为管道的执行顺序（伪代码描述，详细实现在 `import_cmd.py`）：

```
1. 读取文件字节，计算 SHA-256 checksum
2. 查询 RawArchiveItem WHERE checksum = ?
   - 若存在 → 报告"已导入，跳过"，终止
3. GeminiWebParser.parse(path) → ParseResult
4. 开启数据库事务：
   a. INSERT RawArchiveItem (id=uuid4, platform="gemini_web",
      source_type="google_takeout", imported_at=now(), checksum, payload, metadata)
5. 对 ParseResult.conversations 中的每条对话：
   a. 开启子事务（savepoint）
   b. INSERT Conversation ON CONFLICT (platform, source_conversation_id) DO NOTHING
      → 若跳过，记录 conv_skipped_count + 1，跳过该对话的消息
   c. 对每条 ParsedMessage：
      INSERT MessageRecord ON CONFLICT DO NOTHING
      → 若跳过，记录 msg_skipped_count + 1
   d. 释放 savepoint
6. 提交主事务
7. 报告：新建 conversation 数、跳过数、新建 message 数、跳过数
```

步骤 4 与步骤 5 共享同一个数据库事务，保证 `RawArchiveItem` 与其对应的 `Conversation`/`MessageRecord` 要么全部提交，要么全部回滚。若整体失败，`RawArchiveItem` 不会孤立存在。

### 4.6 幂等性策略

| 层级 | 机制 | 处理方式 |
|---|---|---|
| 文件级 | `RawArchiveItem.checksum UNIQUE` | 相同文件 → 提前终止，不开启事务 |
| 对话级 | `UNIQUE (platform, source_conversation_id)` | `INSERT ... ON CONFLICT DO NOTHING` |
| 消息级 | partial unique index on `(conversation_id, source_message_id) WHERE source_message_id IS NOT NULL` | `INSERT ... ON CONFLICT DO NOTHING` |

若消息无 `source_message_id`，通过 `"{source_conversation_id}:{index}"` 格式生成确定性代理 ID，填入 `source_message_id` 字段，使幂等约束生效。该生成逻辑在解析阶段完成，不在 DB 层处理。

### 4.7 错误处理

- 解析失败（JSON 格式错误、必需字段缺失）：抛出明确异常，打印错误位置，终止导入，不做部分提交。
- 数据库约束冲突以外的写入错误：事务回滚，报告错误，不静默跳过。
- 单条消息内容为空字符串：记录警告，但不阻塞导入（`content NOT NULL` 不允许 null，但允许空字符串）。

---

## 5. File and Module Impact

step-2 新增以下文件：

```
backend/
  app/
    ingest/
      __init__.py
      base.py            # ParsedMessage, ParsedConversation, ParseResult dataclasses
      gemini_web.py      # GeminiWebParser
    cli/
      __init__.py
      import_cmd.py      # argparse 入口 + 导入管道函数
  tests/
    ingest/
      __init__.py
      test_gemini_web.py   # parser 单元测试（不依赖数据库）
    test_import_pipeline.py  # 导入管道集成测试（依赖数据库）
```

修改以下文件：

- `backend/pyproject.toml`：新增 `[project.scripts]` 条目 `pce-import = "app.cli.import_cmd:main"`。

不修改以下文件：

- `app/models/`：step-1 建立的 ORM 模型无需变更。
- `alembic/versions/`：无新迁移，现有 Schema 已满足 step-2 需求。
- `app/api/health.py`：不修改。

---

## 6. Implementation Plan

### Phase 1 — 格式验证与解析器

1. 获取一份真实 Gemini Web Google Takeout 导出文件（ZIP），解压后检查实际 JSON 结构，修正 §4.3 中假定的字段名。
2. 实现 `app/ingest/base.py`（数据类定义）。
3. 实现 `app/ingest/gemini_web.py`：ZIP/JSON 自动检测、JSON 加载、conversation 遍历、字段映射、role 转换（`"model"` → `"assistant"`）、代理 `source_message_id` 生成。
4. 在 `tests/ingest/test_gemini_web.py` 中使用真实文件的片段（脱敏后）验证 `ParseResult` 输出，不依赖数据库。

### Phase 2 — 导入管道与 CLI

1. 实现 `app/cli/import_cmd.py`：
   - `argparse` 接受 `--file <path>` 与可选的 `--db-url <url>`（不提供时读取 `DATABASE_URL` 环境变量）。
   - 实现导入管道函数（checksum 检查 → 写 raw archive → 写 conversations/messages）。
   - 实现导入摘要报告（新建/跳过计数）。
2. 更新 `pyproject.toml`，注册 `pce-import` 命令。
3. 在 `tests/test_import_pipeline.py` 中实现集成测试：使用测试用 fixture 文件，验证三张表的记录数与幂等行为。

### Phase 3 — 真实数据验收

1. 使用真实 Gemini Web 导出文件执行 `pce-import`，确认 DoD 中的四个条件全部成立。
2. 在数据库中查询三张表，人工抽查若干 conversation 与 message 内容是否与原始导出一致。

---

## 7. Constraints and Invariants

- `RawArchiveItem.payload` 写入后不得被修改，导入管道不允许在写入后更新该字段。
- `RawArchiveItem.platform` 固定为 `"gemini_web"`，`source_type` 固定为 `"google_takeout"`；这两个值不得作为参数暴露给 CLI 调用方。
- 所有时间字段以 UTC 写入；解析器在处理时间戳时，若输入为 ISO 8601 字符串，需统一转换为 UTC `datetime` 对象再传入 DB。
- 消息的 `content` 字段只保存原始文本，不做任何截断、清洗或语义加工。
- `source_conversation_id` 必须唯一标识一条对话；若导出文件中不存在对话 ID，则基于**对话自身内容**生成确定性代理 ID，格式为 `"gemini_web:synthetic:{sha256_hex[:16]}"`，其中 `sha256_hex` 是 `"{title}||{role0}:{content0}||{role1}:{content1}||..."` 字符串的 SHA-256 十六进制摘要。代理 ID 不得包含文件 checksum，以保证相同逻辑对话在不同导出文件中映射到同一 `source_conversation_id`，从而被 `UNIQUE (platform, source_conversation_id)` 约束正确去重。
- `RawArchiveItem.payload` 归档提取后的 JSON 内容（对 ZIP 输入为解压后目标文件的 JSON 对象；对直接 JSON 输入为文件解析后的 JSON 对象）。ZIP 容器本身不归档；该限制在 §3 已明确。

---

## 8. CLI 接口定义

```
pce-import --file <path> [--dry-run] [--db-url <url>]
```

| 参数 | 说明 |
|---|---|
| `--file` | 必填，导出文件路径（ZIP 或 JSON） |
| `--dry-run` | 可选，解析并报告统计，不写入数据库 |
| `--db-url` | 可选，覆盖 `DATABASE_URL` 环境变量 |

**输出示例（成功）：**
```
Importing: Takeout.zip
RawArchiveItem: created (checksum: abc12345)
Conversations: 42 created, 0 skipped
Messages: 1,283 created, 0 skipped
Done.
```

**输出示例（重复导入）：**
```
Importing: Takeout.zip
RawArchiveItem: already imported (checksum: abc12345), skipping.
```

**输出示例（解析错误）：**
```
Importing: Takeout.zip
ParseError: expected list at root, got dict. Aborting.
```

---

## 9. Test Plan

### 9.1 解析器单元测试（无数据库）

- 给定格式正确的 JSON fixture，验证 `ParseResult` 中 conversation 数、message 数与字段值。
- 验证 `"model"` 角色映射为 `"assistant"`。
- 验证多段 `content` 拼接结果。
- 验证无 `conversationId` 时代理 ID 生成的确定性（相同输入→相同 ID）。
- 验证 ZIP 文件自动解压与 JSON 定位。
- 验证格式错误时抛出异常，不返回部分结果。

### 9.2 导入管道集成测试（依赖数据库）

集成测试使用测试专用数据库（通过环境变量或 pytest fixture 隔离），不共享开发数据库。

- 导入一份合法 fixture 文件，验证三张表的记录数符合预期。
- 验证 `RawArchiveItem.payload` 与原始 JSON 内容完全一致。
- 验证 `Conversation` 与 `MessageRecord` 关键字段（`role`、`content`、`timestamp`、`source_conversation_id`）有值。
- 验证重复导入相同 fixture 文件后，三张表记录数不变（幂等性）。
- 验证导入后使用不同 checksum 的文件（内容相同但 JSON 空格变化）能正确检测为新文件，且 conversation 级别因 unique 约束而跳过：对含原生 `conversationId` 的对话，`source_conversation_id` 不变故跳过；对使用内容哈希代理 ID 的对话，JSON 空格变化不影响对话内容，故代理 ID 不变，同样跳过。

### 9.3 真实数据验收

- 在本地环境使用真实 Google Takeout Gemini 导出文件执行 `pce-import`，确认 DoD §2.1 ~ §2.4。
- 验证至少 10 条 `MessageRecord` 内容与 Google Takeout 原始内容人工比对一致。

---

## 10. Assumptions and Open Risks

- **假定：** Gemini Web Google Takeout 导出包含完整历史对话，不存在截断或分页限制。**风险：** 若实际导出存在消息内容截断，`MessageRecord.content` 将存入不完整文本；当前 step 不处理此情形，记录至 §11 跟踪。
- **假定：** 每条导出对话至少包含一条消息。**风险：** 若存在空对话（无消息），导入管道应写入 `Conversation` 但不写入任何 `MessageRecord`；解析器需处理此边界情况。
- **假定：** 真实导出文件的 JSON 字段名与 §4.3 假定结构一致。**风险：** 实际字段名可能不同；Phase 1 第一步的格式验证是必须先完成的前置动作，不得在验证前提交解析器代码。
- **已知约束：** 单次导入处理整个文件，对于包含数千条对话的大型 Takeout 文件，内存占用可能较高。当前不优化此路径；如有实际问题，在 step-2 内增量式逐对话处理即可，无需 step-3 介入。

---

## 11. Deviations

无。当前 step 计划与 `./OVERVIEW.md` 保持一致，不需要向 Appendix A 追加 deviation 记录。
