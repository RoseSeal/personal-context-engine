# ADR (Architectural Decision Records)

## 2026-07-20: MCP 适配层取独立 stdio 进程而非 fastapi-mcp 挂载

### Context
step-4 / step-5 冻结读写契约后,需要把记忆检索暴露给 MCP 客户端(Claude Code / Cowork)。候选:fastapi-mcp 直接把 FastAPI 端点转为 MCP 工具(零样板,同进程);官方 mcp SDK 独立 stdio server,内部 httpx 调 REST。

### Decision
独立 stdio server(`app/mcp/`,optional dependency group),工具描述手写、HTTP 核心为注入 client 的纯函数;REST 契约保持唯一真源。

### Rationale
fastapi-mcp 的工具 schema 由 OpenAPI 机械生成,对 LLM 的可用性差(参数噪声、描述缺失);同进程挂载削弱"适配层可随时删除"的隔离承诺。独立进程多一跳 HTTP,但换来三点:工具面向 LLM 精心设计、适配层与核心服务完全解耦、stdio 是 MCP 客户端最通用的接入形态。代价(uvicorn 须常驻)对本就常驻的本地服务不构成负担。

---

## 2026-07-19: WRITE_CONTRACT 引入 local-only token——从无认证到最低写入保护

### Context
v0.2 读 API 显式无认证(本地部署边界内,访问控制由"仅监听 localhost"承担)。step-5 引入首批写入端点后,写路径的风险不对称:误写/恶意写会污染权威记忆库,而读只有泄露风险且本地边界已covered。

### Decision
写入端点要求 `Authorization: Bearer <PCE_WRITE_TOKEN>`(env 配置,`secrets.compare_digest` 比较),外加 loopback 来源检查;token 未配置时端点整体 503——默认安装不开放写入。读 API 保持无认证。CORS 维持 GET-only,浏览器侧 fetch 无法触达写端点(明文 token 落浏览器 JS 即等同泄露)。

### Rationale
这是"无认证"与"完整认证体系"之间的刻意中间态:token 轮换、多用户、多 tenant 均延后到远程访问真实出现的版本(v0.3+),避免为不存在的威胁模型预建设施。写读不对称的保护强度与其风险不对称一致。已知局限已文档化:reverse proxy 后 loopback 检查失效,该部署形态在 v0.2 显式不支持。

---

## 2026-07-19: agent_tool 平台延后——v0.2 仅承接 chat product

### Context
记忆来源上,AI chat 产品(Gemini/ChatGPT/Claude 导出)与 agent 工具(Claude Code / Codex / Gemini CLI 的本地 session 记录)是两类形态。OVERVIEW 起草时需决定 v0.2 边界。

### Decision
v0.2 只接 chat product(`conversation_kind=chat_product` 整段入库);agent_tool 平台及其 chunk classifier(user_intent / ai_discussion / generated_artifact 三分类)整体延后,不预留 schema 之外的任何实现。

### Rationale
chat product 导出是稳定的官方格式,解析成本可控;agent_tool 的 transcript 是高噪声日志流,直接整段入库会污染语义记忆层(与 ADR-0001@workspace 的 low-copy 判断一致),而做好 chunk 分类本身是独立的设计问题。先用三平台真实数据验证三层骨架,再决定 agent_tool 的接入语义,避免 schema 被未验证的分类需求绑架。`conversation_kind` 开放枚举已为其预留位置,延后不产生迁移债。

---

## 2026-05-21: v0.2 Schema Reshape & Breaking API Changes

### Context
v0.1 was conversation-centric, which failed to accurately represent granular activities (like Gemini My Activity) and couldn't support multi-source events (reading, tasks, etc.).

### Decision
- Reshape schema to `RawEvidence` / `SourceEvent` / `MemoryItem`.
- Explicitly allow breaking `v0.1` console-api-contract to shift towards a memory-centric API.
- Re-import v0.1 data into the new schema instead of complex data migration.

### Rationale
Unified skeleton is essential for cross-platform timeline and search. Breaking the API early is better than carrying legacy baggage into later versions.

---

## 2026-05-21: Merging RawArchiveItem into RawEvidence

### Context
v0.1 had `RawArchiveItem`. v0.2 introduced `RawEvidence`.

### Decision
Deprecate `RawArchiveItem` and merge its semantics into `RawEvidence`.

### Rationale
Having two raw layers is redundant. `RawEvidence` with `source_system` and `source_id` covers all use cases of `RawArchiveItem`.

---

## 2026-05-21: Granular Activity Modeling for Gemini Web

### Context
Gemini Web Takeout HTML provides activities, not full conversations with IDs. v0.1 tried to group them into "pseudo-conversations".

### Decision
Model Gemini Web Takeout as `gemini_activity` SourceEvents. One activity = one MemoryItem.

### Rationale
Avoids fake titles and incorrect grouping. Provides a more honest representation of the source data.

---

## 2026-05-21: Relaxing RawEvidence.checksum Uniqueness

### Context
Multiple exports of the same activity might result in identical HTML fragments but different export cutoff dates.

### Decision
Relax `checksum` uniqueness and use `(source_system, source_id, evidence_cutoff_date)` as the uniqueness constraint.

### Rationale
Allows keeping snapshots of the same evidence across different export dates. Checksum remains an index for content lookup.
