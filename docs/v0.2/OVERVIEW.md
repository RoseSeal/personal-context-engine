# Personal Context Engine — v0.2 Overview

## 目标

`v0.2` 将 PCE 从 conversation-only 数据地基扩展为多源 personal semantic memory core 的最小可执行版本。

版本目标不是实现完整画像或自动 insight，而是先建立统一的多源记忆骨架：

> 多来源事件 → RawEvidence / SourceEvent / MemoryItem → timeline / memory search → 可追溯回来源。

## 范围

### In Scope

- 建立 `RawEvidence` / `SourceEvent` / `MemoryItem` 的最小后端模型。
- 将现有 `Conversation` / `MessageRecord` 映射到多源模型，不破坏 v0.1 API。
- 接入两个低风险来源：
  - DID reading event / recommendation exposure。
  - Console Tasks semantic work event。
- 提供统一 source timeline API 与 memory search API。
- 引入 `privacy_class` 与 reference-only raw evidence 规则。

### Out of Scope

- 不接入 Mobile Bridge 个人记录。
- 不接入 Lazy Pet episode / memory file。
- 不实现日记入口。
- 不实现用户画像、项目画像、兴趣趋势或 context pack。
- 不复制 DID source pipeline、Console task ledger、runner logs、diff/test output 或项目产物原文。

## 数据原则

`v0.2` 采用以下规则：

- 文本优先、语义优先、引用优先、低复制。
- ingest 阶段不判断语义价值。
- 大文本、网页 snapshot、附件与项目产物优先保存引用、摘要与 checksum。
- 多媒体原始字节不进入 PCE 主库；只有用户显式标记为语义证据时保存引用。
- 派生层筛选必须可解释、可追溯、可重算、可关闭。

## Definition of Done

1. 后端存在 `RawEvidence` / `SourceEvent` / `MemoryItem` 最小持久化模型。
2. 现有 conversation 数据可映射为 `memory_type=conversation` 的记忆项或等价视图。
3. DID 可写入推荐曝光、阅读、跳过、收藏或反馈事件。
4. Console Tasks 可写入 semantic work journal event，并保留 task/proposal/artifact 引用。
5. Timeline API 可按 source、time、project、privacy_class 查询事件。
6. Memory search API 可跨 conversation、reading_signal、work_journal 返回结果。
7. reference-only raw evidence 的 `raw_ref`、checksum、metadata 可追溯。

## 后续版本

- `v0.3`：接入 diary 与 Lazy Pet episode / memory file summary。
- `v0.4`：接入 Mobile Bridge personal record / diary quick capture / expense。
- `v0.5+`：派生画像、兴趣趋势与 context pack。
