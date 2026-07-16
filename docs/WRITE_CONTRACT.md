# PCE 写入契约

> 协议版本：未起草（骨架占位）
>
> 本协议遵循 workspace `docs/PROTOCOLS.md` §二（公共语义）和 §三（版本演进规则），使用以下公共类型：
> `privacy_class` / `consent_scope` / `raw_format` / `is_reference_only` / `checksum` / `conversation_kind` / `TEXT_THRESHOLD`
>
> 字段语义、枚举值域、`TEXT_THRESHOLD` 规则以 workspace `docs/PROTOCOLS.md` §二 为准，本文档不复述。

## 定位

本契约定义外部生产方向 PCE 写入语义记忆的标准接口。

消费方：PCE（personal-context-engine）
授权生产方：DID / Lazy Pet / ANHS / Console Tasks

## 引用优先规则（摘要）

文本格式且 size ≤ `TEXT_THRESHOLD` → 直接存体（`is_reference_only = false`）。
超限或非文本 → reference 路径（`is_reference_only = true`，`raw_ref` 指向对象存储）。
完整规则见 workspace `docs/PROTOCOLS.md` §二 引用优先三件套。

## 待起草内容

起草时（PCE v0.1 就绪后）补充以下各节，公共字段引用 workspace `docs/PROTOCOLS.md` §二 不复述：

- **写入端点**：路径、方法、认证方式。
- **RawEvidence schema**：`body` / `ref` / `metadata` 完整字段（参见 `personal-context-engine/` 内部模型定义）。
- **各生产方的数据类型映射**：
  - DID：推荐曝光、阅读决策、话题兴趣信号
  - Lazy Pet：episode 摘要、记忆文件快照引用、偏好变化、工作流日志事件
  - ANHS：创作决策
  - Console Tasks：任务/提案决策、工作 session 派生事件、产物引用
- **`conversation_kind` 路由规则**：`chat_product` 整段入库；`agent_tool` chunk 分类器输出三类（user_intent / ai_discussion / generated_artifact），第三类仅存引用。
- **DID snapshot 策略**：metadata + excerpt（200–500 字）+ snapshot ref，三项必填。
- **`TEXT_THRESHOLD` 最终值**：已锁定为 **64 KB**（UTF-8 bytes）。文本格式且 size ≤ 64 KB 时，主库保存 `raw_body`；否则保存 `raw_ref`。
- **错误码**：按 workspace `docs/PROTOCOLS.md` §二 段位，重点覆盖 `409`（去重）、`413`（超限未走 reference）、`422`（`privacy_class=secret` 直写）。
