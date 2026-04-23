# Personal Context Engine — Project Overview

> 本文档汇总项目前期讨论中已经形成稳定判断的内容，并明确区分「当前应做」与「后续方向」。采用第三方、客观语气，用于指导工程启动阶段的决策边界。

---

## 1. 项目定位

### 1.1 一句话定义

> Personal Context Engine 是一个面向个人的 **conversation-memory core**：统一收集跨平台 AI 对话记录，保存完整原文，在此之上支持检索、按专题组织、基础 insight 生成，以及带历史上下文的对话延续。

### 1.2 三层定位划分

为避免长期愿景与当前工程范围混淆，显式分为三层：

| 层级 | 定位 | 当前状态 |
|------|------|---------|
| 愿景层 | Personal Cognitive Operating System | 长期方向，不在当前实现范围 |
| 项目层 | Conversation-Memory Core | **本项目当前目标** |
| 扩展层 | News / Search / Learning / Review / Task 等 Personal Modules | 后续方向，保留记录 |

核心原则：**愿景可以是 OS，起手必须是 subsystem。**

### 1.3 项目起因

两个独立观察，指向同一根因：

- **观察 1 — Insight 视角残缺。** 现有 AI insight 功能有价值，但仅能看到局部上下文，缺少跨平台、跨时间跨度的完整历史，判断质量受限于输入信息完整度。
- **观察 2 — 对话无沉淀等于消费。** 与 AI 的高质量对话能带来认知刺激，但若不被记录、结构化、复用，收益会迅速蒸发。

**统一根因：** 个人高质量思考分散在不同 AI 平台、不同线程、不同客户端中，缺少统一、持续、可复用的认知资产沉淀系统。

核心转变可概括为：把对话从 **session-based consumption** 变为 **cumulative cognition**。

---

## 2. 价值判断

### 2.1 个人使用价值

1. **跨平台认知资产回收。** 将分散在 ChatGPT / Claude / Gemini / CLI 的对话统一收回。
2. **降低重复上下文成本。** 减少反复解释背景、反复重述历史的开销。
3. **提升 insight 的 grounding。** 为分析提供完整、长期、可验证的数据基础。

### 2.2 展示价值

作为 side project，能体现以下能力：

- AI-native 产品的问题抽象
- 跨来源数据统一与 schema normalization
- topic-based memory 设计
- 检索、时间线、上下文拼接的架构取舍

成立前提是：范围清晰、架构层次明确、有真实 demo。

### 2.3 核心取舍

> 值得做，但只值得做「小而硬」的版本。

不以「大而全的 Personal OS」起步，以 **2–4 周形成 usable MVP** 为时间目标。

---

## 3. 公开核心 / 私人扩展 的分层原则

系统从第一天起就应在概念、文档、模块边界与数据模型上分层（代码仓库可先保持单仓库）。公开核心最终应稳定落地为三类能力，但当前开发顺序以数据入口与检索为先，对话界面在后续阶段接入：

**刀柄（公开核心的三类能力）：**

1. 数据统一入口与存储 —— 跨平台导入 + 标准化 Schema
2. 检索与上下文编译 —— 为所有模块提供「找到相关历史」的能力
3. 对话界面 —— 既是数据来源，也是模块的统一交互入口

**刀片（扩展模块）分类：**

| 类型 | 判断标准 | 举例 |
|------|---------|------|
| 公开模块 | 价值不依赖私有数据，任何人可直接使用 | 新闻总结、联网搜索 |
| 私人扩展 | 价值高度依赖个人历史数据 | 对话整合、认知 insight、学习轨迹 |
| 混合模块 | 框架公开，价值来自个人数据注入 | 学习模块、任务管理 |

公开部分是**平台能力**，私人部分是**数据资产**。

---

## 4. 系统架构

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

**核心设计原则：** 越底层越要稳定。数据层一旦标准化，上层迭代不影响原始资产。

### 4.1 数据层：双层存储

- **Raw Archive Layer** —— 保留完整原始对话，不修改。
- **Knowledge / Memory Layer** —— 在原文之上派生结构化对象（topic、summary、entity、importance）。

两者必须并存：只保留 raw logs 会导致难分析、难复用；只保留结构化提取会丢失原文细节、难追溯。

为同时支撑 raw archive 的可追溯性与 conversation-level UI，标准化层至少区分 `Conversation` 与 `MessageRecord` 两类对象；raw archive 作为不可变导入对象单独保存，供回溯与重建使用。

### 4.2 标准化 Schema（最小集）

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
  id:                     string        // 全局唯一
  platform:               enum          // chatgpt | claude | gemini_web | cli | manual
  source_conversation_id: string        // 原始平台 conversation ID
  title:                  string | null
  started_at:             datetime | null
  updated_at:             datetime | null
  raw_archive_id:         string
  metadata:               object
}

MessageRecord {
  id:                string        // 全局唯一
  conversation_id:   string
  source_message_id: string | null
  timestamp:         datetime | null
  role:              user | assistant
  content:           string        // 原始消息文本，不在原位覆盖加工结果
  topic_ids:         string[]      // 归属专题（自动推断）
  importance:        float | null  // 0-1，支持衰减
  metadata:          object        // 平台专属字段
}
```

**约束：** 原始 `payload` 永远不修改；标准化层的 `content` 只保存原始消息文本，加工结果存于独立字段。conversation list / detail 以 `Conversation` 为主，消息回放与检索以 `MessageRecord` 为主。

### 4.3 导入层

各平台解析器与核心系统**完全解耦**，新增平台不影响核心逻辑。

| 平台 | 导出方式 | 格式特点 |
|------|---------|---------|
| ChatGPT | 官方数据导出 → `conversations.json` | 结构清晰，有时间戳 |
| Claude | claude.ai 数据导出 | 类 JSON |
| Gemini Web | Google Takeout | 格式相对规整 |
| Claude Code CLI | 本地 history 文件 | 需针对性解析 |
| Gemini CLI | 本地 history 文件 | 格式不统一 |
| 手动导入 | 用户粘贴 / 上传 | 兜底方案 |

`v0.1` 仅实现 Gemini Web 导入，其他平台保留为后续解析器扩展点。

### 4.4 知识与检索层：Topic-based，GraphRAG-lite

当前阶段不进入完整 GraphRAG。理由：图构建和关系维护成本高，当前阶段收益未必高于 topic-based 方案的简单实现。

轻量化策略：

- **Topic 作为一级节点。** 专题由聚类自动涌现，不手动分配。
- **图结构只建在高价值位置。** 节点：专题、决策、里程碑、反复出现的概念；边：因果、时序、跨专题引用；叶子（具体消息）只做向量索引。
- **两段式检索：**
  ```
  用户查询
    → Step 1：专题路由（判断归属哪些 topic）
    → Step 2：域内向量检索（只在相关专题内搜索）
    → 拼接上下文 → LLM 生成
  ```

实现边界：`v0.1` 的 topic 仅承担基础标注与浏览分组，不实现专题路由、向量检索或图结构。上述两段式检索属于 `v0.2+` 能力。

### 4.5 分析层（Insight）

Insight 生成时，发送给 LLM 的是**摘要与元数据，而非原始对话内容**（隐私优先）。

可解锁的 insight 类型（随数据量增长逐步启用）：

- **项目层：** 决策链重建、被推翻方案记录、技术选型推理过程
- **认知层：** 反复出现的问题模式（认知盲区）、提问复杂度的时间演化（学习曲线）
- **行为层：** 思维活跃时间分布、top-down vs. bottom-up 倾向

### 4.6 对话层（产品内 direct chat）

产品内对话不能缺失。它既是新数据入口，也是验证 memory/context 有效性的最直接场景，同时形成 archive → memory → chat → writeback 闭环。

不宜过早优先实现：应在数据链路打通之后再接入。

---

## 5. 缓存与成本策略

### 5.1 不做的事

- **不尝试跨模型复用底层 K/V cache。** K/V 绑定具体模型结构、权重、tokenizer、位置编码，公共 API 一般不暴露可移植的底层 KV 接口，跨模型复用基本不可行。

### 5.2 要做的事

- **语义层中间产物缓存：** summary、topic brief、entity extraction、timeline、compiled context pack。
- **稳定前缀设计：** 系统提示、profile、工具定义保持稳定，便于厂商侧 prompt caching。
- **多级摘要与按需编译上下文：** 通过减少无效 token 控制成本。
- **Model-aware context compiler：** 按目标模型/任务编译不同风格的 context artifact。

**结论：** 不缓存神经网络内部态，缓存高价值语义中间产物。

---

## 6. 隐私原则

- **本地优先（local-first）：** 数据存储在用户本地，不上云。
- **LLM 调用只发摘要/元数据**，不发原始对话内容（引入本地模型后此约束可放宽，见 §8）。
- **导出自由：** 用户随时可完整导出个人数据库。

### 产品边界（不做）

- 不替代 ChatGPT / Claude / Gemini（聚合层而非竞品）
- 不把原始对话发送给任何第三方 API
- 不做实时联网搜索（当前聚焦个人历史数据）

---

## 7. MVP 范围与阶段划分

### 7.1 第一阶段 MVP 范围

**v0.1（数据地基 + 最小可见）**

- Gemini Web conversation import
- 原始对话归档
- Schema normalization
- Conversation list / detail view
- 关键词检索
- 基于规则或关键词的基础 topic tagging
- Topic page

`v0.1` 明确不包含：多平台导入、向量检索、summary、timeline、direct chat、GraphRAG-lite、insight。

**v0.2（检索与对话闭环）**

- 语义检索（向量）
- 基础 summary
- Timeline
- 反复出现 topic / pattern insight
- 产品内 direct chat
- Direct chat 的 topic-aware 基础上下文注入

### 7.2 阶段里程碑

| 阶段 | 内容 | 完成标志 |
|------|------|---------|
| 阶段 0（地基） | 标准化数据层 | 能批量导入 Gemini Web 导出文件，查看统一格式历史记录 |
| 阶段 1（可用） | 检索 + 基础对话 | 能检索历史对话；产品内对话自动注入相关历史上下文 |
| 阶段 2（有价值） | 专题化 + GraphRAG-lite | 对话自动分专题，检索走专题路由，关键节点建图 |
| 阶段 3（有壁垒） | Insight 与认知分析 | 认知盲区、学习曲线、决策模式可视化 |

### 7.3 推荐开发顺序

1. 在 WSL 新建目录，初始化 git
2. 先写文档（README、product、mvp、architecture），再写业务代码
3. 定义 unified schema
4. 只接入 Gemini Web 一个数据源
5. 打通真实数据导入 → 存储 → 查看 → 检索
6. 再做 topic organization
7. 再做 summary / timeline / basic insight
8. 最后做 memory-aware direct chat

### 7.4 应避免的常见失误

- 先搭大框架，迟迟导不进第一条真实数据
- 先做 UI，忽视 data pipeline
- 一开始同时支持多个数据源
- 一开始追 GraphRAG
- 不写 non-goals，导致 scope 爆炸

### 7.5 技术选型（第一阶段）

以**最短路径打通真实数据**为第一原则：

- Backend：FastAPI
- Database：PostgreSQL + pgvector
- Frontend：React（Vite 或 Next.js 皆可，优先简单）

即便采用 PostgreSQL + pgvector，`v0.1` 也只使用关系存储部分；向量检索能力在 `v0.2` 才启用。

**第一阶段不引入：** 图数据库、复杂 agent 框架、过度基础设施组件。

---

## 8. 开放问题（尚未决策）

以下问题尚未形成稳定判断，需在相应阶段前确认。

### 8.1 对话界面的定位

- **选项 A — 纯路由层：** 本产品是更智能的前端，实际调用仍走 Claude / GPT 的 API。更易实现，定位清晰。
- **选项 B — 替代层：** 在本产品内聊就够了，不再打开 claude.ai / ChatGPT。体验闭环，但冷启动更难，与「不把订阅转为 API」的原则存在张力。

### 8.2 本地模型引入时机

本机硬件（AMD R5 7500F / RX 7800 XT / 32GB RAM）可运行 7B 量化模型（Qwen、Mistral 等）。若引入：

- Insight 可直接使用原文，不受「只发摘要」约束
- 完全离线，数据安全性最高
- 代价：部署复杂度上升，模型能力弱于云端 API

待决定引入阶段。

---

## 9. 后续方向（Backlog / Future Considerations）

以下内容**当前明确不做**，但保留记录，作为后续扩展层候选。列入此处不代表承诺实现。

### 9.1 扩展模块（Personal Modules）

- 新闻日报总结
- 联网搜索增强
- 学习模块
- 任务管理
- 项目协作
- 完整 cognitive cockpit / dashboards
- 多模型 / 多 agent 编排

### 9.2 更深层的分析能力

- 完整 GraphRAG（实体级图建模与图查询）
- 深层个人建模
- 复杂 automation / workflow

### 9.3 对外形态

- 公开 SaaS 产品化逻辑
- 商业化路径

### 9.4 其他

- 跨模型 K/V cache 复用（当前已判为不可行，仅作记录）

---

## 10. 前置工作

进入本项目前已完成一个原型验证：**MemChat** —— 基于 React + Anthropic API + `window.storage` 的单入口聊天应用，实现了基础记忆写入、TF-IDF 检索注入上下文、「做梦」整理记忆（LLM 去重/合并/重评分）、记忆侧边栏等能力。

MemChat 验证了核心交互模型的可行性，是本项目对话层的前身。本项目在其基础上升级数据层与检索层，将其纳入更完整的系统架构。其具体实现不直接复用。
