# TODO

## Gemini Web My Activity 导入粒度修正

- 状态：已完成 (v0.2 schema)
- 范围：PCE ingest / Data Model
- 详情：已在 v0.2 step-2 中通过 `RawEvidence` / `SourceEvent` / `MemoryItem` 重新建模。Takeout HTML 中的每个 activity 现在落到独立的 `gemini_activity` SourceEvent，不再伪装为 conversation。
- 后续：需在 step-4 完成 API 迁移，使 Console 能够基于新 schema 展示 activity 粒度。
