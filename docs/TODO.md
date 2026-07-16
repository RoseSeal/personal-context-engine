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

- 状态：已解锁、搁置（memory-api-contract 已随 step-4 冻结；收拢期间不开工，为重启首选入口——见 workspace `docs/PROJECTS.md` 收拢声明）
- 范围：PCE API 层外挂适配（新增模块，不改动现有 REST）
- 详情：在 memory-api-contract 之上包薄 MCP server（FastAPI 生态有 fastapi-mcp 等现成方案），暴露 memory search / timeline / 来源回溯 / 写入工具，供 Cowork、Claude Code 等 MCP 客户端使用。适配层不含业务逻辑、不持有权威数据，可随时删除；REST 契约保持唯一真源。
- 动机：全量记忆整理完成后的首个日常消费面。MCP 为开放协议，不绑定单一厂商客户端。后续可选：Cowork live artifact 基于该 MCP 做轻量记忆检索视图。
