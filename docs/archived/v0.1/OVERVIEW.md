---
name: v0.1
description: 数据地基与最小可见版本——打通 Gemini Web 导入到列表/检索/Topic 浏览的完整链路
last_updated: 2026-05-21
status: done
derives_from: ../../../overview.md#版本路线
---

# Personal Context Engine — v0.1 Overview

> 本文档将 `../../../overview.md` 中的 `v0.1` 范围收紧为可执行版本边界，用于约束后续 step 与代码实现。

---

## 1. Positioning

`v0.1` 是项目的数据地基与最小可见版本。目标不是证明完整 memory system 已成立，而是先证明一条真实数据链路可以稳定打通：Gemini Web 导出数据 → 原始归档 → 标准化存储 → 列表/详情查看 → 关键词检索 → 基础 topic 浏览。首个平台固定为 Gemini Web；在 `v0.1` 完成前，不扩展到 ChatGPT、Claude、CLI 或其他数据源。

---

## 2. Version-Level Definition of Done

以下条件同时成立时，`v0.1` 视为完成：

1. 能导入至少一份真实的 Gemini Web 导出文件，导入过程不丢失任何 conversation 或消息。
2. 导入后可通过 PCE 后端 API 获取 conversation 列表，并读取单个 conversation 的完整消息序列。
3. 关键词检索 API 可返回相关 conversation 或消息结果，并提供足够字段供 Console 跳转至详情。
4. Topic API 可按基础 topic 返回归组后的 conversation 列表，Console 负责页面呈现。
5. raw archive 层保留原始导出内容，不在原位修改。
6. 系统不依赖第二个平台支持、向量检索、direct chat 或 insight 能力即可完整运行。

---

## 3. Non-Goals

**本版本不做（延后至 v0.2+）：**

- 多平台导入（ChatGPT、Claude Web、Gemini CLI、Claude Code CLI）
- 语义/向量检索
- 自动 topic 路由与 GraphRAG-lite
- 对话 summary、timeline、pattern insight
- 产品内 direct chat
- 本地模型接入
- Topic 的高级路由职责（v0.1 的 topic 仅用于基础标注与浏览分组）

**明确不做（不在本项目规划范围内）：**

- SaaS 公开化与商业化
- 完整 GraphRAG（实体级图建模与图查询）

---

## 4. Step Breakdown

### step-1 — 项目初始化与数据层定义

- **Objective:** 搭建项目骨架，定义统一数据库 Schema（RawArchiveItem、Conversation、MessageRecord），使后续所有 step 在同一数据契约上开发。
- **Input dependencies:** 无。
- **Deliverables:** 可运行的后端项目（FastAPI + PostgreSQL），数据库迁移脚本，三张核心表已创建。
- **Step DoD:**
  1. 项目目录结构就位（FastAPI、Alembic 或等效迁移工具、PostgreSQL 连接配置）。
  2. `RawArchiveItem`、`Conversation`、`MessageRecord` 三张表按标准化 Schema 创建，字段与约束符合 `../../../overview.md` 标准化 Schema 章节定义。
  3. 本地开发环境可运行后端服务，数据库连接正常，健康检查端点可达。
- **Scope ceiling:** 不实现业务逻辑，不实现任何 API 路由，不启动前端，不引入 pgvector 扩展。

### step-2 — Gemini Web 解析器与导入管道

- **Objective:** 实现 Gemini Web 导出文件的解析器，将原始数据写入 RawArchiveItem 并标准化为 Conversation + MessageRecord，打通完整导入链路。
- **Input dependencies:** step-1（数据库与 Schema 就位）。
- **Deliverables:** Gemini Web 解析器模块，导入 CLI 命令或 API 端点，导入后三张表的记录可在数据库中查询。
- **Step DoD:**
  1. 至少一份真实 Gemini Web 导出文件可成功导入，不丢失 conversation 或消息。
  2. `RawArchiveItem.payload` 保留原始内容，未修改。
  3. `Conversation` 与 `MessageRecord` 关键字段（时间戳、role、content）有值，按标准化 Schema 填充。
  4. 重复导入同一文件不产生重复记录（幂等性）。
- **Scope ceiling:** 不实现其他平台解析器，不实现 API 展示端点，不实现 topic tagging。

### step-3 — 后端 API（列表、详情、关键词检索）

- **Objective:** 提供 Conversation 列表、单条详情（含消息序列）以及关键词检索三个 REST 端点，供前端直接消费。
- **Input dependencies:** step-2（数据已可导入并存储）。
- **Deliverables:** 三个 REST API 端点（conversation list、conversation detail、keyword search），OpenAPI schema 或接口文档。
- **Step DoD:**
  1. `GET /conversations` 返回分页 conversation 列表，包含 title、platform、时间戳等基本字段。
  2. `GET /conversations/{id}` 返回单条 conversation 的完整消息序列，消息按时间顺序排列。
  3. `GET /search?q=<keyword>` 在 conversation title 与 MessageRecord content 中执行关键词匹配，返回相关结果。
  4. 三个端点均有基本错误处理，不向客户端暴露数据库内部错误。
- **Scope ceiling:** 不实现向量检索，不实现 topic 相关端点，不实现前端页面。

### step-4 — Console 界面集成契约

- **Objective:** 明确 PCE 与 Console 的 Memory 界面集成契约，使 Console 可通过 PCE HTTP API 浏览和检索已导入的历史对话。
- **Input dependencies:** step-3（后端 API 可用）。
- **Deliverables:** Console 消费的接口契约文档或 OpenAPI 补充说明，覆盖 conversation list、conversation detail、keyword search 三类视图所需字段。
- **Step DoD:**
  1. `GET /conversations` 的响应字段足以支撑 Console 的 conversation list 视图。
  2. `GET /conversations/{id}` 的响应字段足以支撑 Console 的 conversation detail 视图，消息顺序与 role 信息明确。
  3. `GET /search?q=<keyword>` 的响应字段足以支撑 Console 的 search results 视图，并包含可跳转到 conversation detail 的标识。
  4. PCE backend 离线、空数据、无搜索结果等状态在契约中明确，使 Console 可展示稳定状态而非暴露后端错误。
- **Scope ceiling:** 不在 PCE 仓库实现前端页面，不引入 React/Vite/Next.js，不实现 direct chat，不实现 insight 面板。

### step-5 — 基础 Topic 标注与 Console Topic 契约

- **Objective:** 为已导入的 conversation/message 实现基于规则或关键词的基础 topic tagging，并提供 Console 可消费的 topic 浏览 API。
- **Input dependencies:** step-3（后端 API 框架就位，可添加 topic 端点）、step-4（Console 集成契约就位）。
- **Deliverables:** Topic tagging 逻辑（后端），topic 相关 API 端点（topic list、topic detail），Console topic 视图所需字段契约。
- **Step DoD:**
  1. 已导入的 conversation/message 可自动或批量获得基础 topic 标注。
  2. `GET /topics` 返回可用 topic 列表。
  3. `GET /topics/{id}/conversations` 返回该 topic 下的 conversation 列表。
  4. Topic API 响应字段足以支撑 Console 展示 topic 列表，并进入某 topic 查看归组的 conversation。
  5. Topic 标注不使用向量检索或 LLM 调用，仅使用规则或关键词匹配。
- **Scope ceiling:** 不实现 topic 路由、向量检索或图结构；不实现 insight 或 summary。

---

## 5. Sequencing Constraints

五个 step 严格顺序执行，无并行阶段：step-1 → step-2 → step-3 → step-4 → step-5。

唯一例外：step-5 后端 tagging 逻辑在技术上可在 step-2 完成后提前开始，但建议推迟至 step-3 完成后合并实现——原因是 topic API 端点必须复用 step-3 建立的路由框架，且需要沿用 step-4 明确的 Console 集成契约。

---

## 6. Open Questions

- Topic tagging 的具体规则集（关键词列表、分类逻辑）由 step-5 确定，当前仅约束「不使用向量检索或 LLM」。
- Console 侧是否需要新增或调整 Memory 页面，由 Console 项目在消费 PCE API 时决定；PCE 仅维护后端契约。

---

## Appendix A — Active Deviations

### Entries

_empty until the first deviation is recorded_
