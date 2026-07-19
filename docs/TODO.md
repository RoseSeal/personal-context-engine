# TODO

## Gemini Web My Activity 导入粒度修正

- 状态：已完成 (v0.2 schema)
- 范围：PCE ingest / Data Model
- 详情：已在 v0.2 step-2 中通过 `RawEvidence` / `SourceEvent` / `MemoryItem` 重新建模。Takeout HTML 中的每个 activity 现在落到独立的 `gemini_activity` SourceEvent，不再伪装为 conversation。
- 后续：step-4 已完成 API 迁移（`/memory/timeline` 以 `gemini_activity` 粒度出事件）；Console 展示迁移由 Console 项目自行决定，收拢期间搁置。

## RawEvidence 原文读取端点

- 状态：deferred（触发条件：MCP 适配层的来源回溯工具需要 raw 原文时）
- 范围：PCE API 层（新增只读端点，如 `GET /memory/evidence/{id}`）
- 详情：v0.2 step-4 的 memory item detail API 只返回 `RawEvidence` 描述符（含 `checksum` / `raw_ref`），不内联 `raw_body`。若 MCP 适配层或其他消费方需要原文，再补独立端点；详见 `v0.2/step-4.md` §4.4。

## PCE MCP server 适配层

- 状态：v0 已完成（2026-07-20）
- 范围：PCE API 层外挂适配（`backend/app/mcp/`，optional dependency group `mcp`，不改动现有 REST）
- 详情：设计与工具契约见 `docs/mcp-adapter.md`。官方 `mcp` SDK（FastMCP）独立 stdio server，4 个工具：`memory_search` / `memory_timeline` / `memory_item_detail` / `write_work_journal_event`；httpx 调 REST，零业务逻辑，可随时删除。已验证：16 项单元/集成测试 + stdio 真实冒烟（对 7301 条真实记忆检索与回溯）。
- 后续可选：Cowork live artifact 基于该 MCP 做轻量记忆检索视图；`reading_signal` 写工具与 RawEvidence 原文工具按需求触发（后者见上一条 deferred 项）。
