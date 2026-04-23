# Personal Context Engine

一个面向个人的 conversation-memory core：统一收集来自 ChatGPT、Claude、Gemini、CLI 等来源的 AI 对话记录，保存完整原始内容，在此之上支持检索、按专题组织、基础 insight 生成，以及带历史上下文的对话延续。

> 愿景可以是 OS，起手必须是 subsystem。

---

## 项目定位

项目分为三层，以避免长期愿景与当前工程范围混淆：

| 层级 | 定位 | 当前状态 |
|------|------|---------|
| 愿景层 | Personal Cognitive Operating System | 长期方向 |
| 项目层 | **Conversation-Memory Core** | **当前目标** |
| 扩展层 | News / Search / Learning / Review / Task 等 Personal Modules | 后续方向 |

核心转变：把对话从 **session-based consumption** 变为 **cumulative cognition**。

---

## 问题起点

- **Insight 视角残缺：** 现有 AI insight 功能有价值，但只能看到局部上下文，缺少跨平台、跨时间跨度的完整历史。
- **对话无沉淀等于消费：** 与 AI 的高质量对话能带来认知刺激，但若不被记录、结构化、复用，收益会迅速蒸发。

**统一根因：** 个人高质量思考分散在不同 AI 平台与客户端中，缺少统一、持续、可复用的认知资产沉淀系统。

---

## 系统架构（分层）

```
交互层 (UX)        对话 · insight · 专题 · timeline
分析层 (AI)        insight 生成 · 模式识别 · 认知建模
检索层             专题路由 → 域内向量检索 + 关键词过滤
知识层             专题图谱 · 实体关系 · 向量索引
数据层             标准化 Schema · 原始记录永久存档
导入层             ChatGPT · Claude · Gemini · CLI · 手动
```

核心设计原则：越底层越要稳定；原始 `content` 永远不修改，加工结果存于独立字段。

---

## 当前 MVP 范围

### v0.1（数据地基 + 最小可见）

- 单平台 conversation import
- 原始对话归档
- Schema normalization
- 列表与详情视图
- 关键词检索
- 基础 topic tagging + topic page

### v0.2（检索与对话闭环）

- 语义检索（向量）
- 基础 summary
- Timeline
- 反复出现 topic / pattern insight
- 产品内 direct chat
- 对话的 topic-aware 上下文注入

### 阶段里程碑

| 阶段 | 内容 | 完成标志 |
|------|------|---------|
| 0 地基 | 标准化数据层 | 能批量导入 ChatGPT / Claude 导出文件 |
| 1 可用 | 检索 + 基础对话 | 能检索历史；产品内对话自动注入上下文 |
| 2 有价值 | 专题化 + GraphRAG-lite | 自动分专题，检索走专题路由 |
| 3 有壁垒 | Insight 与认知分析 | 认知盲区、学习曲线、决策模式可视化 |

---

## 非目标 (Non-goals)

以下内容**当前明确不做**：

- 完整 GraphRAG（仅采用 GraphRAG-lite）
- 深层个人建模、复杂 automation、多 agent 编排
- 新闻日报、联网搜索、学习模块、任务管理、项目协作
- 精细 dashboards、完整 cognitive cockpit
- 完整 public SaaS 逻辑、商业化
- 跨模型 K/V cache 复用（已判为不可行）

详细 backlog 见 [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md#9-后续方向backlog--future-considerations)。

---

## 隐私原则

- 本地优先（local-first），数据不上云
- LLM 调用只发摘要 / 元数据，不发原文
- 支持完整导出个人数据库

---

## 技术选型（第一阶段）

以最短路径打通真实数据为第一原则：

- Backend：FastAPI
- Database：PostgreSQL + pgvector
- Frontend：React（Vite 或 Next.js）

不引入：图数据库、复杂 agent 框架、过度基础设施组件。

---

## 开放问题

尚未决策的关键问题，详见 [docs/PROJECT_OVERVIEW.md §8](docs/PROJECT_OVERVIEW.md#8-开放问题尚未决策)：

1. 对话界面定位：纯路由层 vs. 替代层
2. 本地模型的引入时机
3. 数据优先接入哪个平台

---

## 文档索引

- [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) — 完整项目概述、架构说明、MVP 范围、开放问题与后续方向
- `raw-doc/` — 原始讨论文档（归档用途）
