---
name: v0.2
description: 多源 personal semantic memory core 的最小可执行版本——schema 重塑、Gemini/ChatGPT/Claude 三平台导入、Memory 中心 API
last_updated: 2026-05-21
status: draft
derives_from: ../../overview.md#版本路线
---

# Personal Context Engine — v0.2 Overview

> 本文档将 `../../overview.md` 中的 `v0.2` 范围收紧为可执行版本边界，用于约束后续 step 与代码实现。

---

## 1. Positioning

`v0.2` 把 PCE 从 conversation-only 数据地基重塑为多源 personal semantic memory core 的最小可执行版本。版本闭环要建立的是统一的多源记忆骨架：

> 多来源 raw → `RawEvidence` / `SourceEvent` / `MemoryItem` → timeline / memory search → 可追溯回来源。

v0.1 仅承接 Gemini Web 在 conversation 表面下的 activity 数据，导致 Console Memory 表现失真，且 schema 无法承接 ChatGPT / Claude 与未来多源信号。`v0.2` 一次性承担 conversation → memory 的语义升级，并**显式允许破坏 v0.1 的 `console-api-contract`**：v0.1 的 Conversation 中心 API 在 v0.2 内被 Memory 中心契约取代，Console Memory 页面同步迁移。

v0.2 内接入的来源限定为：Gemini Web（修正 activity 粒度）、ChatGPT、Claude 三个 AI chat product，加 DID reading event、Console Tasks semantic work event 两个低风险非对话来源。其他来源（Mobile Bridge、Lazy Pet、Diary）与画像 / insight 能力一律延后。

v0.2 不实现完整画像或自动 insight；版本目标只到"统一骨架 + 跨源 timeline / search + 可追溯回来源"。

v0.2 继承的 v0.1 假设：

- raw-first：raw 一旦写入即不可变；同来源重复导入只 upsert 派生层，raw 保留全部历史快照。
- 文本优先、语义优先、引用优先、低复制；ingest 阶段不判断语义价值。
- 本地优先：数据存储在用户本地，LLM 调用默认只发摘要与元数据。
- Topic 标注沿用 v0.1 规则 / 关键词实现，不引入向量或 LLM。

---

## 2. Version-Level Definition of Done

以下条件同时成立时，`v0.2` 视为完成：

1. 后端存在 `RawEvidence` / `SourceEvent` / `MemoryItem` 持久化模型；v0.1 的 `RawArchiveItem` / `Conversation` / `MessageRecord` 三表已停止写入，只读保留为 backup，v0.1 数据通过重导落入新 schema。
2. Gemini Web、ChatGPT、Claude 三平台均可成功导入真实导出文件，不丢失原始内容；同平台多次导出可幂等累积。
3. 每条 `RawEvidence` 携带 `evidence_cutoff_date` 与 `checksum`；reference-only 时携带可解析的 `raw_ref`。
4. Gemini Web activity 粒度的修正落地：每条 activity 落到独立 `gemini_activity` `SourceEvent`，不再伪装为 conversation。
5. DID 可写入 recommendation exposure / read / skip / save / feedback 事件；Console Tasks 可写入 semantic work journal event，并保留 task / proposal / artifact 引用。
6. Memory search API 可跨 `conversation_turn` / `gemini_activity` / `reading_signal` / `work_journal_event` 返回结果，响应统一为 `MemoryItemHit` 抽象。
7. Timeline API 可按 source、time、project、`privacy_class` 查询事件，默认排序 `occurred_at NULLS LAST → captured_at` 兜底。
8. `WRITE_CONTRACT v0` 文档与 local-only token 机制落地；写入端点幂等。
9. `memory-api-contract.md` 计划在 step-4 取代 `console-api-contract.md`（后者归档）；Console Memory 页面后续将基于新契约工作。

---

## 3. Non-Goals

**本版本不做（延后至 v0.3+）：**

- 不接入 Mobile Bridge personal record / diary quick capture / expense。
- 不接入 Lazy Pet episode / memory file。
- 不实现日记入口。
- 不实现用户画像、项目画像、兴趣趋势、context pack 或任何派生 insight。
- 不接入 agent_tool 平台（Claude Code / Codex / Gemini CLI），也不实现 user-intent / ai-discussion / generated-artifact chunk classifier。
- 不引入向量检索或 LLM 调用。

**明确不做（不在本项目规划范围内）：**

- 不复制 DID source pipeline、Console task ledger、runner logs、diff / test output 或项目产物原文。
- 不引入跨设备同步、SaaS 公开化或远程访问。

---

## 4. Step Breakdown

### step-1 — Schema 重塑与迁移路径

- **Objective:** 建立 `RawEvidence` / `SourceEvent` / `MemoryItem` 后端 schema 与迁移脚本；停止向 v0.1 三表写入；固化跨步骤共享的数据约定（时间字段、幂等 key、阈值、`raw_ref` 落盘机制）。
- **Input dependencies:** 无。
- **Deliverables:**
  - 新三表 SQLAlchemy 模型与 Alembic 迁移。
  - v0.1 三表的只读保留状态：写路径停用，读路径可暂留兼容旧入口。
  - `raw_body` / `raw_ref` 阈值落盘工具。
- **Step DoD:**
  1. 三张新表创建成功，字段、约束、索引符合 `../../overview.md` 多源语义 Schema 章节，且实现 `(source_system, source_id)` 唯一约束作为三层共同幂等 key。
  2. `occurred_at` / `captured_at` / `evidence_cutoff_date` 三字段分工在表与代码注释中明确，不互相回填。
  3. `source_event_kind` 实现为开放枚举，推荐值 `conversation_turn` / `gemini_activity` / `reading_signal` / `work_journal_event` 已登记，新增需在 `memory-api-contract.md` 中登记。
  4. `raw_body` / `raw_ref` 阈值按 64KB（UTF-8 encoded bytes）、checksum 用 `sha256(raw_body_bytes)`、`raw_ref` 落盘到 `data/raw_ref/<source_system>/<sha256-prefix>/<sha256>.<ext>`；> 阈值或非文本来源强制走 `raw_ref`。
  5. v0.1 三表写入路径全部停用，旧表保留只读；`RawArchiveItem` 不再写入，语义并入 `RawEvidence`。
- **Scope ceiling:** 不实现任何 importer、读取 API 端点或写入端点；不动 Topic 表 schema（由 step-6 处理）。

### step-2 — Gemini Web activity 粒度修正与重导

- **Objective:** 修正 `gemini_web` importer 输出到 v0.2 schema，把 Takeout HTML 的每个 activity 落到独立 `gemini_activity` `SourceEvent` 与 `MemoryItem`，并通过重导回收 v0.1 已导入的 Gemini Web 数据。
- **Input dependencies:** step-1。
- **Deliverables:**
  - 重写后的 `gemini_web` importer，默认扫描 `data/imports/gemini_web/`（zip 或解压目录）。
  - 重导脚本 / CLI，可幂等多次运行。
- **Step DoD:**
  1. 每条 Takeout activity 落到一条 `RawEvidence` + 一条 `gemini_activity` `SourceEvent` + 一条独立 `MemoryItem`，不再合成"伪 conversation"。
  2. `MemoryItem.title` 取 user prompt 首行截断；无可用 prompt 时显式留 `null`，不伪造。
  3. `evidence_cutoff_date` 取自 Takeout 导出文件的时间标记（文件名或 manifest）；无可解析时间时落 `null`，并在 `RawEvidence.metadata` 中记录原因。
  4. 同一 `(gemini_web, activity_id)` 的重复导入幂等：`RawEvidence` 按 `evidence_cutoff_date` 保留快照，`SourceEvent` / `MemoryItem` upsert 到最新一份 raw。
  5. v0.1 已导入的真实 Gemini Web 导出在重导后，新 schema 中 `MemoryItem` 条目数 ≥ v0.1 schema 中 `Conversation` 条目数（activity 不应丢失）。
- **Scope ceiling:** 不接 ChatGPT / Claude；不动 API 与 Console 契约；不引入将多个 activity 合并为 conversation 的启发式。

### step-3 — ChatGPT 与 Claude 导入接入

- **Objective:** 实现 ChatGPT 与 Claude 官方 data export 的解析器，按真正的 conversation 粒度落 `conversation_turn` `SourceEvent`，由 `MemoryItem` 聚合多轮。
- **Input dependencies:** step-1。
- **Deliverables:**
  - `chatgpt` 与 `claude` 两个 importer，默认扫描 `data/imports/chatgpt/` 与 `data/imports/claude/`。
  - `pce-import` CLI 适配新平台。
- **Step DoD:**
  1. ChatGPT 与 Claude 真实导出文件可成功解析：一个 conversation → 多条 `conversation_turn` `SourceEvent`，由一条 `MemoryItem` 聚合。
  2. `evidence_cutoff_date` 取自导出文件的导出时间（zip metadata 或 manifest）；无可解析时间时落 `null` 并在 metadata 中记录原因。
  3. 同一 `(source_system, source_conversation_id)` 的多次全量导出幂等：`RawEvidence` 保留历史快照，`SourceEvent` / `MemoryItem` upsert 到最新一份 raw。
  4. 三平台共享 `MemoryItem` schema，差异仅体现在 `SourceEvent.kind` 与 importer。
- **Scope ceiling:** 不接 agent_tool 平台；不实现 chunk classifier；不修改读取 API 端点（由 step-4 处理）。

### step-4 — `memory-api-contract` 与 Memory 视图 API

- **Objective:** 起草 `memory-api-contract.md`，实现 timeline、跨源 memory search、memory item detail 三类只读 API，并把 `console-api-contract.md` 归档。
- **Input dependencies:** step-2 或 step-3 至少完成一个（主库中存在新 schema 数据）。
- **Deliverables:**
  - `docs/memory-api-contract.md` 与对应 API 端点实现。
  - 旧 `console-api-contract.md` 移入 `docs/archived/`。
  - `MemoryItemHit` 响应抽象的 schema 定义。
- **Step DoD:**
  1. Timeline API 可按 source、time、project、`privacy_class` 过滤；默认排序 `occurred_at NULLS LAST → captured_at` 兜底。
  2. Memory search API 跨 `conversation_turn` / `gemini_activity` / `reading_signal` / `work_journal_event` 返回 `MemoryItemHit`；字段至少含 `memory_item_id` / `memory_type` / `title` / `snippet` / `occurred_at` / `source_system` / `privacy_class` / 跳转标识。
  3. Memory item detail API 可返回单条 `MemoryItem` 与其聚合的 `SourceEvent` 序列，保留来源 `RawEvidence` 追溯链。
  4. 离线、空数据、权限不足等错误状态在新契约中显式列出，沿用 v0.1 错误状态契约风格。
  5. 旧 `console-api-contract.md` 已归档；Console Memory 页面可基于新契约迁移。
- **Scope ceiling:** 不实现写入端点（由 step-5 处理）；不实现 Console 前端；不引入认证。

### step-5 — `WRITE_CONTRACT v0` 与本地写入端点

- **Objective:** 落地 DID / Console Tasks 提交事件的写入端点；起草 `WRITE_CONTRACT.md`；引入 local-only token 作为写入端点的最低访问保护。
- **Input dependencies:** step-1。
- **Deliverables:**
  - 写入端点：`reading_signal` 与 `work_journal_event` 两类。
  - `docs/WRITE_CONTRACT.md` v0 版本。
  - local-only token 配置与校验实现。
- **Step DoD:**
  1. 客户端在 payload 中提交 `source_system` + `source_id`，PCE 按 `(source_system, source_id)` upsert。
  2. 写入端点校验 local-only token；只读 GET API 保持无认证。
  3. `WRITE_CONTRACT.md` 列出两类事件 schema、必填字段、错误状态、幂等语义。
  4. 缺失 token / 缺失字段 / `privacy_class` 不合法 等错误状态有明确响应码与 `detail`。
- **Scope ceiling:** 不实现真实 DID / Console Tasks 客户端集成（PCE 侧只提供契约）；不做 token 轮换、多用户认证或多 tenant 隔离。

### step-6 — Topic 标注迁移到 MemoryItem

- **Objective:** 把 v0.1 的 Topic 规则迁移到新 schema，针对 `MemoryItem` 打标，并保证 Topic API 在新契约下可工作。
- **Input dependencies:** step-2、step-3、step-4。
- **Deliverables:**
  - `MemoryItem.topic_ids` 字段与对应迁移。
  - `pce-tag` CLI 适配新 schema。
  - Topic 相关端点在 `memory-api-contract.md` 中的章节。
- **Step DoD:**
  1. v0.1 Topic 规则在新 schema 上工作；`MemoryItem.topic_ids` 可由 `pce-tag` 写入。
  2. `GET /topics` 与 `GET /topics/{id}/memory-items`（或等价端点）按新契约返回 `MemoryItemHit`。
  3. 跨平台的 `MemoryItem`（Gemini activity / ChatGPT conversation / Claude conversation）均可被打标。
- **Scope ceiling:** 不引入向量检索或 LLM；不引入 topic 自动聚类、GraphRAG-lite 或 topic 路由。

---

## 5. Sequencing Constraints

- step-1 阻塞所有后续步骤：schema 与共享约定（时间字段、阈值、幂等 key、`raw_ref` 路径）未到位前，其他步骤无法独立产出可验证成果。
- step-2 与 step-3 / step-5 之间存在 **共享 writer 的隐藏依赖**：step-3 在 §4.1 中把 step-2 内联在 `app/cli/import_cmd.py` 的三层 upsert helper（`_write_activity_batch` 等）抽出到 `app/ingest/v02_writer.py::write_three_layers`，step-5 写端点直接复用该 writer。因此实际顺序为 step-2 → step-3 →（step-5 ∥ step-3 剩余 importer 工作 ∥ step-4 部分）。详见 Appendix A D-2。
- step-3 内部：writer 抽出（Phase A）一经合入，ChatGPT 解析器（Phase C）、Claude 解析器（Phase D）、step-5 写端点可三路并行；它们仅依赖 writer 接口，互不共享代码。
- step-4 仍只要求 step-2 或 step-3 中**至少一个**完成，以便基于真实 `MemoryItem` 数据起草契约与 API 测试；不强制等两者齐全。
- step-6 必须等 step-2、step-3、step-4 全部完成：需要所有平台的 `MemoryItem` 存在，且 `memory-api-contract.md` 的 Topic 章节有处可追加。
- 外部硬阻塞：测试数据依赖用户在 `data/imports/<platform>/` 下放置真实 Gemini Web Takeout、ChatGPT data export、Claude data export，对应步骤的真实导入验证需等这些样本到位。

---

## 6. Open Questions

- DID 与 Console Tasks 的具体事件 schema 细节（字段命名、是否需要 `trace_id` 等）由 step-5 在 `WRITE_CONTRACT.md` 中确定，本 overview 不预定。
- Console Memory 前端在 step-4 完成后的迁移节奏由 Console 项目自行决定；PCE 仅保证 `memory-api-contract` 稳定。
- v0.1 三表 backup 的实际保留窗口（一个版本周期 = v0.2 全期 vs v0.3 启动前）需在 v0.3 OVERVIEW 起草时确认。

### ADR companion entries

以下决策伴随 v0.2 落地，应在版本周期内（**不阻塞 step-1 启动**）补录到根级 `ADR.md`，目的是留下可对外讲述的设计记录：

- v0.2 一次性破坏 v0.1 API + 重导：取舍与回滚方案。
- `RawArchiveItem` 并入 `RawEvidence`：双 raw 层的废弃理由。
- Gemini Web 选 activity 粒度：与"Conversation 中心"语义的张力与折中。
- WRITE_CONTRACT 引入 local-only token：从无认证到最低写入保护的过渡。
- agent_tool 平台延后：v0.2 仅承接 chat product 的范围决定。

补录窗口：建议在对应 step 实现完成后、版本 `status` 翻 `completed` 之前；不作为任何 step 的硬前置。

---

## Appendix A — Active Deviations

### Entries

#### D-1 放宽 `raw_evidence.checksum` 唯一约束

- **Affected body item:** §4.3 "幂等 key 与重复导入"中 "`checksum` 唯一负责内容级去重" 表述；step-1 (`docs/v0.2/step-1.md` §4.1) `raw_evidence` 表的 `UNIQUE (checksum)` 约束。
- **Triggered by:** step-2。
- **Date:** 2026-05-21。
- **Reason:** `better-approach`。
- **Temporary handling:** step-2 附带 Alembic migration `0004_relax_raw_evidence_checksum_unique.py`，将 `uq_raw_evidence_checksum` 降级为非唯一索引 `ix_raw_evidence_checksum`。`RawEvidence` 唯一性退到 step-1 已有的两条 partial unique `uq_raw_evidence_system_id_cutoff` / `uq_raw_evidence_system_id_null_cutoff`。
- **Canonical resolution:** v0.2 翻 `completed` 时，§4.3 改写为"`(source_system, source_id, evidence_cutoff_date)` 是 `RawEvidence` 的唯一性主轴；`checksum` 为内容查询索引，不承担去重"；step-1.md §4.1 同步删除 `UNIQUE (checksum)`，保留 `ix_raw_evidence_checksum`。
- **Rationale:** 同 activity 跨次导出 HTML 字节几乎必然相同；保留 `UNIQUE (checksum)` 会让"按 `evidence_cutoff_date` 保留快照"无法实施——DoD §2 第 2 条与 §4.6 step-2 DoD #4 因此名存实亡。降级唯一性后，per-cutoff 快照在 schema 层成立。

#### D-2 step-3 抽出共享三层 writer，step-2 / 3 / 5 实际为串行 + 局部并行

- **Affected body item:** §5 "step-2 / step-3 / step-5 之间无强依赖，可并行推进" 表述；step-2 已落地的 `app/cli/import_cmd.py::_write_activity_batch` 等内联 helper。
- **Triggered by:** step-3。
- **Date:** 2026-05-22。
- **Reason:** `better-approach`。
- **Temporary handling:** step-3 §4.1 把 step-2 内联的三层 upsert helper 抽出到 `app/ingest/v02_writer.py::write_three_layers`，返回 `WriteResult`（含 ids + per-record created/updated 状态），供 ChatGPT / Claude importer 与 step-5 写端点共享。新串行：step-2 → step-3 Phase A（writer 抽出）→ step-3 Phase C/D ∥ step-5 ∥ step-4。
- **Canonical resolution:** v0.2 翻 `completed` 时，§5 改写为新顺序；step-1.md 在历史中保留"writer 由 step-3 抽出"，避免事后改 step-1 范围。
- **Rationale:** step-2 实现时无法预知 step-3 / step-5 会复用三层 upsert 模式；事实证明可重用率 ≥ 70%。继续让两个下游 step 复制粘贴会让 partial unique 处理、order-preserving dedup、status detection 出现多份分叉实现，长期维护成本远高于一次抽出。
