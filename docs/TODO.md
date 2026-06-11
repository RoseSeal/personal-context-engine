# TODO

## Gemini Web My Activity 导入粒度修正

- 状态：已完成 (v0.2 schema)
- 范围：PCE ingest / Data Model
- 详情：已在 v0.2 step-2 中通过 `RawEvidence` / `SourceEvent` / `MemoryItem` 重新建模。Takeout HTML 中的每个 activity 现在落到独立的 `gemini_activity` SourceEvent，不再伪装为 conversation。
- 后续：需在 step-4 完成 API 迁移，使 Console 能够基于新 schema 展示 activity 粒度。

## PCE MCP server 适配层

- 状态：待启动（触发条件：v0.2 step-4 memory-api-contract 冻结）
- 范围：PCE API 层外挂适配（新增模块，不改动现有 REST）
- 详情：在 memory-api-contract 之上包薄 MCP server（FastAPI 生态有 fastapi-mcp 等现成方案），暴露 memory search / timeline / 来源回溯 / 写入工具，供 Cowork、Claude Code 等 MCP 客户端使用。适配层不含业务逻辑、不持有权威数据，可随时删除；REST 契约保持唯一真源。
- 动机：全量记忆整理完成后的首个日常消费面。MCP 为开放协议，不绑定单一厂商客户端。后续可选：Cowork live artifact 基于该 MCP 做轻量记忆检索视图。
