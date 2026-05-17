# TODO

## Gemini Web My Activity 导入粒度修正

- 状态：待处理
- 范围：PCE ingest / Console Memory 展示契约
- 背景：当前已接入 Console 消费 PCE 后，Gemini Web 历史在 Memory 页面中表现为大量 `Untitled conversation`，且每个 conversation 通常只有一条 user 消息和一条 assistant 消息。
- 已确认现象：
  - 当前导入源为 Google Takeout `My Activity/Gemini Apps/*.html`，不是包含完整 conversation id、title、messages 的结构化 conversation archive。
  - PCE 当前 HTML importer 遍历每个 `div.outer-cell` activity，并将单个 activity 解析为一个 `ParsedConversation`。
  - HTML activity 分支将 `title` 设为 `null`，并用 `gemini_web:activity:<hash>` 合成 `source_conversation_id`。
  - 因此 Console 只是如实展示 PCE API 返回的数据；核心问题在 PCE 对 My Activity HTML 的建模粒度。
- 待判断方向：
  - 若 Gemini 可导出包含真实 conversation id / title / message list 的 JSON，应优先用该格式重新导入。
  - 若只能使用 My Activity HTML，应将该来源明确建模为 activity/event 粒度，或设计可解释的启发式合并策略；启发式合并不能声称恢复原始 Gemini conversation。
- 后续处理要求：
  - 不应仅在 Console 侧伪造标题或合并展示来掩盖数据建模问题。
  - PCE API 命名、数据模型、导入文档和 Console Memory 展示语义需要保持一致。
