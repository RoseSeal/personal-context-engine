# Personal Context Engine

## 项目定位

Personal Context Engine（以下简称 PCE）是一个面向个人的 **conversation-memory core**：统一收集跨平台 AI 对话记录，永久保留原始档案，在此之上支持检索、按专题组织、基础 insight 生成、以及带历史上下文的对话延续。

为避免长期愿景与当前工程范围混淆，显式分为三层：

| 层级 | 定位 | 当前状态 |
|------|------|---------|
| 愿景层 | Personal Cognitive Operating System | 长期方向，不在当前实现范围 |
| 项目层 | Conversation-Memory Core | **本项目当前目标** |
| 扩展层 | News / Search / Learning / Review / Task 等 Personal Modules | 后续方向，保留记录 |

核心原则：**愿景可以是 OS，起手必须是 subsystem。**

项目的核心转变是把对话从 *session-based consumption* 变为 *cumulative cognition*：个人高质量思考分散在不同 AI 平台、不同线程、不同客户端中，缺少统一、持续、可复用的认知资产沉淀系统。

## 在 my-projects 中的位置

PCE 是 my-projects workspace 中的核心能力项目，但**不是其他项目的父目录**。其他项目通过文档化契约与 PCE 集成，不进入 PCE 子目录，也不依赖 PCE 之外的其他项目。

按 `../INTEGRATION_MAP.md` 的归属划分：

- **PCE 自有职责**：长期记忆、对话归档、标准化消息 schema、检索、专题页、用户与项目画像。
- **PCE 不承担**：任务执行（→ MAC）、信息抓取（→ DID）、小说创作工作流（→ ANHS）、companion-agent 控制环（→ Lazy Pet）。

与其他项目的契约（PCE 视角）：

| 对端 | 流向 | 内容 |
|------|------|------|
| Mobile Agent Console | MAC → PCE | 任务执行摘要写入 |
| Daily Intelligence Digest | DID → PCE | 选定文章与阅读决策写入 |
| AI Novel Hardness System | 双向 | 读取创作画像，写入创作决策 |
| Lazy Pet | 双向 | 提供用户/项目上下文检索；接收 Lazy Pet 的交互摘要 |
| Console | PCE → Console | 提供 conversation 列表/详情/搜索/topic API |

PCE 不存储任务日志、digest 原文、小说章节正文。集成方通过 summary、selected records、profile 与文档化 schema 接入。

## 设计原则

### 原则 1：Raw-first，永不修改原文

`RawArchiveItem.payload` 一旦写入即不可变。标准化层（`Conversation` / `MessageRecord`）从原文派生，但不在原位覆盖加工结果。

理由：只保留 raw logs 会导致难分析、难复用；只保留结构化提取会丢失原文细节、难追溯。两者必须并存。

### 原则 2：Local-first

数据存储在用户本地，不上云。LLM 调用默认只发摘要与元数据，不发原始对话内容（引入本地模型后此约束可放宽）。用户随时可完整导出个人数据库。

### 原则 3：公开核心 / 私人扩展分层

系统从第一天起在概念、文档、模块边界、数据模型上分层（代码仓库可先单仓）。

- **刀柄（公开核心）**：数据统一入口与存储、检索与上下文编译、对话界面。
- **刀片（扩展模块）**：公开（新闻摘要、联网搜索）/ 私人（认知 insight、学习轨迹）/ 混合。

公开部分是平台能力，私人部分是数据资产。

### 原则 4：先小后大

不以"大而全 Personal OS"起步。以 2–4 周形成 usable MVP 为时间目标，先打通"导入 → 存储 → 查看 → 检索"，再叠加 topic、summary、insight。

## 系统架构

```
┌─────────────────────────────────────────────────────┐
│                    交互层 (UX)                        │
│  对话界面 · insight 面板 · 专题浏览 · timeline         │
├─────────────────────────────────────────────────────┤
│                    分析层 (AI)                        │
│  insight 生成 · 模式识别 · 问题演化 · 认知建模         │
├─────────────────────────────────────────────────────┤
│                    检索层 (Retrieval)                 │
│  专题路由 → 域内向量检索 + 关键词过滤                  │
├─────────────────────────────────────────────────────┤
│                    知识层 (Graph + Vector)            │
│  专题图谱 · 实体关系 · 向量索引 · 重要性权重           │
├─────────────────────────────────────────────────────┤
│                    数据层 (Core Asset)                │
│  标准化 Schema · 原始记录永久存档 · 跨平台元数据       │
├─────────────────────────────────────────────────────┤
│                    导入层 (Ingestion)                 │
│  ChatGPT · Claude · Gemini · CLI · 手动输入           │
└─────────────────────────────────────────────────────┘
```

设计要点：越底层越要稳定。数据层一旦标准化，上层迭代不影响原始资产。

### 数据层：双层存储

- **Raw Archive Layer**：保留完整原始对话，不修改。
- **Knowledge / Memory Layer**：在原文之上派生结构化对象（topic、summary、entity、importance）。

为同时支撑 raw archive 的可追溯性与 conversation-level UI，标准化层至少区分 `Conversation` 与 `MessageRecord` 两类对象；raw archive 作为不可变导入对象单独保存。

### 标准化 Schema（最小集）

```
RawArchiveItem {
  id:          string            // 全局唯一
  platform:    enum              // chatgpt | claude | gemini_web | cli | manual
  source_type: string            // 如 google_takeout
  imported_at: datetime
  checksum:    string
  payload:     json/blob         // 原始导出内容，永久保留，不修改
  metadata:    object
}

Conversation {
  id:                     string
  platform:               enum
  source_conversation_id: string
  title:                  string | null
  started_at:             datetime | null
  updated_at:             datetime | null
  raw_archive_id:         string
  metadata:               object
}

MessageRecord {
  id:                string
  conversation_id:   string
  source_message_id: string | null
  timestamp:         datetime | null
  role:              user | assistant
  content:           string        // 原始消息文本
  topic_ids:         string[]      // 自动推断
  importance:        float | null  // 0-1
  metadata:          object
}
```

约束：原始 `payload` 永远不修改；`MessageRecord.content` 只保存原始消息文本，加工结果存于独立字段。Conversation list/detail 以 `Conversation` 为主，消息回放与检索以 `MessageRecord` 为主。

### 导入层

各平台解析器与核心系统完全解耦，新增平台不影响核心逻辑。

| 平台 | 导出方式 | 格式特点 |
|------|---------|---------|
| ChatGPT | 官方数据导出 → `conversations.json` | 结构清晰，有时间戳 |
| Claude | claude.ai 数据导出 | 类 JSON |
| Gemini Web | Google Takeout | 格式相对规整 |
| Claude Code CLI | 本地 history 文件 | 需针对性解析 |
| Gemini CLI | 本地 history 文件 | 格式不统一 |
| 手动导入 | 用户粘贴 / 上传 | 兜底方案 |

`v0.1` 仅实现 Gemini Web 导入，其他平台保留为后续解析器扩展点。

### 检索层：Topic-based GraphRAG-lite

当前阶段不进入完整 GraphRAG（图构建与关系维护成本高于收益）。轻量化策略：

- **Topic 作为一级节点**，由聚类自动涌现。
- **图结构只建在高价值位置**：节点为专题、决策、里程碑、反复出现的概念；叶子（具体消息）只做向量索引。
- **两段式检索**：用户查询 → Step 1 专题路由 → Step 2 域内向量检索 → 拼接上下文 → LLM 生成。

实现边界：`v0.1` 的 topic 仅承担基础标注与浏览分组，不实现专题路由、向量检索或图结构。两段式检索属 `v0.2+`。

### 分析层（Insight）

Insight 生成时，发送给 LLM 的是摘要与元数据，而非原始对话内容（隐私优先）。

可解锁类型（随数据量增长逐步启用）：
- 项目层：决策链重建、被推翻方案记录、技术选型推理过程。
- 认知层：反复出现的问题模式、提问复杂度的时间演化。
- 行为层：思维活跃时间分布、top-down vs bottom-up 倾向。

### 对话层（产品内 direct chat）

产品内对话既是新数据入口，也是验证 memory/context 有效性的最直接场景，形成 archive → memory → chat → writeback 闭环。不宜过早优先实现：在数据链路打通后再接入。

## 前端形态

PCE 不维护独立前端。Console 作为统一前端消费 PCE 的 HTTP API，承担所有可视化职责。Console 中对应页面（按 `../console/DESIGN_BRIEF.md`）：

- **Memory: conversation list**（P1）：列出 imported AI conversation records，支持按平台、时间范围、消息数过滤。
- **Memory: conversation detail**（P1）：左栏消息流（按 role 渲染 markdown），右栏元数据（id / source / topics / raw archive 入口）。
- **Memory: search results**（P2）：跨 conversation / message 维度的关键词检索。
- **Workspace home 的 Recent 卡片**：消费近期 conversation 列表。

PCE backend 的契约边界：

- `v0.1`：提供 conversation list / detail / 关键词搜索的只读 REST API；topic 字段返回基础标签即可。
- `v0.2+`：在已有契约上扩展 search 的语义模式、topic 路由结果、direct chat 写入与上下文注入接口。

PCE backend 离线时 Console 的 Memory 段应展示 offline 状态而非报错。

## 缓存与成本策略

不做：
- **不尝试跨模型复用底层 K/V cache**。K/V 绑定具体模型结构、权重、tokenizer、位置编码，跨模型复用基本不可行。

要做：
- **语义层中间产物缓存**：summary、topic brief、entity extraction、timeline、compiled context pack。
- **稳定前缀设计**：系统提示、profile、工具定义保持稳定，便于厂商侧 prompt caching。
- **多级摘要与按需编译上下文**：通过减少无效 token 控制成本。
- **Model-aware context compiler**：按目标模型/任务编译不同风格的 context artifact。

结论：不缓存神经网络内部态，缓存高价值语义中间产物。

## 版本路线

本节只锚定方向意图——每一版要让什么成立。具体范围、DoD、step 拆分由 `docs/vX.X/OVERVIEW.md` 下沉承担，本节不复述。

- **v0.1 — 数据地基与最小可见**：让"导入 → 存储 → 查看 → 检索"的最短路径成立。技术栈选型在 v0.1 锁定（FastAPI + PostgreSQL，前端经 Console 消费）。
- **v0.2 — 检索与对话闭环**：让 memory-aware 对话成立——语义检索、基础 summary、产品内 direct chat 与 topic-aware 上下文注入。
- **v0.3+ — 专题化与 GraphRAG-lite**：让"对话自动分专题、检索走专题路由、关键节点建图"成立。
- **v1.0 起 — Insight 与认知分析**：让认知盲区、学习曲线、决策模式的可视化沉淀成立。

技术栈选型只在版本切换需要变更时才在 overview 层留下记录；日常实现细节属于 step 文档。

## 目标函数与决策判据

优先级（高到低）：

1. 数据可追溯性（raw payload 不可改）
2. 隐私边界（local-first，LLM 只发摘要）
3. 检索有效性（用户能找到对的历史）
4. 成本可控（缓存语义中间产物）

## 开放问题

以下问题尚未形成稳定判断，需在相应阶段前确认。

### 对话界面的定位

- **选项 A — 纯路由层**：本产品是更智能的前端，实际调用仍走 Claude / GPT 的 API。更易实现，定位清晰。
- **选项 B — 替代层**：在本产品内聊就够了，不再打开 claude.ai / ChatGPT。体验闭环但冷启动更难，与"不把订阅转为 API"原则存在张力。

### 本地模型引入时机

本机硬件（AMD R5 7500F / RX 7800 XT / 32GB RAM）可运行 7B 量化模型。若引入：insight 可直接使用原文；完全离线；代价是部署复杂度上升、模型能力弱于云端。待定。

## 不做的事

明确排除以避免范围蔓延：

- 不替代 ChatGPT / Claude / Gemini（聚合层而非竞品）
- 不把原始对话发送给任何第三方 API
- 不做实时联网搜索（当前聚焦个人历史数据）
- 不在 `v0.1` 提供向量检索、summary、timeline、direct chat、GraphRAG-lite、insight
- 不修改 raw payload，不在 `MessageRecord.content` 上覆盖加工结果
- 不尝试跨模型 K/V cache 复用
- 不预先搭大框架而迟迟导不进第一条真实数据
- 不在数据链路未通时优先做 UI 或 direct chat

## 后续方向（Backlog）

以下当前明确不做，但保留记录，作为后续扩展层候选。列入此处不代表承诺实现。

- 扩展 Personal Modules：新闻日报总结、联网搜索、学习模块、任务管理、项目协作、cognitive cockpit、多模型 / 多 agent 编排
- 完整 GraphRAG（实体级图建模与图查询）
- 深层个人建模、复杂 automation / workflow
- 公开 SaaS 化与商业化路径

## 前置工作

进入本项目前已完成原型验证：**MemChat**——基于 React + Anthropic API + `window.storage` 的单入口聊天应用，实现基础记忆写入、TF-IDF 检索注入上下文、"做梦"整理记忆（LLM 去重/合并/重评分）、记忆侧边栏。MemChat 验证了核心交互模型可行性，是本项目对话层的前身。本项目在其基础上升级数据层与检索层，纳入更完整系统架构，其具体实现不直接复用。
