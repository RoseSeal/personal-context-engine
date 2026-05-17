---
step: step-4
title: Console 界面集成契约
last_updated: 2026-05-17
status: pending review
source_overview: ./OVERVIEW.md
---

# step-4 — Console 界面集成契约

## 1. Anchored Step Entry

- **Objective:** 明确 PCE 与 Console 的 Memory 界面集成契约，使 Console 可通过 PCE HTTP API 浏览和检索已导入的历史对话。
- **Input dependencies:** step-3（后端 API 可用）。
- **Deliverables:** Console 消费的接口契约文档，覆盖 conversation list、conversation detail、keyword search 三类视图所需字段。
- **Step DoD:**
  1. `GET /conversations` 的响应字段足以支撑 Console 的 conversation list 视图。
  2. `GET /conversations/{id}` 的响应字段足以支撑 Console 的 conversation detail 视图，消息顺序与 role 信息明确。
  3. `GET /search?q=<keyword>` 的响应字段足以支撑 Console 的 search results 视图，并包含可跳转到 conversation detail 的标识。
  4. PCE backend 离线、空数据、无搜索结果等状态在契约中明确，使 Console 可展示稳定状态而非暴露后端错误。
- **Scope ceiling:** 不在 PCE 仓库实现前端页面，不引入 React/Vite/Next.js，不实现 direct chat，不实现 insight 面板。

本文件将 `./OVERVIEW.md` 中的 step-4 展开为实现级执行计划，不重定义 step 边界、DoD 或版本范围。

---

## 2. Current State

step-3 已实现三个只读 REST 端点，并在 `./step-3.md` 中标记为 `pending review`。当前实现位于 `backend/app/api/conversations.py`、`backend/app/api/search.py`、`backend/app/schemas/conversation.py` 与 `backend/app/schemas/search.py`。step-4 基于 step-3 当前实现与 `./step-3.md` §4、§8 中定义的 API 字段进行缺口分析，将结论落入契约文档。

契约文档的主要消费方是 Console 项目，由 Console 项目在消费 PCE API 时决定是否新增或调整 Memory 页面；PCE 在本 step 仅产出契约，不实现 Console 侧逻辑。

---

## 3. Scope and Non-Goals

### In Scope

- 针对 Console 三类视图（conversation list / detail / search results）进行字段缺口分析。
- 将分析结论落入正式契约文档 `docs/v0.1/console-api-contract.md`。
- 契约文档覆盖：视图与 API 的字段映射、格式约定（时间戳、null 处理）、错误状态处理规则。
- 若缺口分析发现 step-3 API 字段不足，在 step-3 内修补并以偏差记录方式追加到本文件的 Deviations 节。

### Deferred

- topic 视图契约：延后至 step-5；step-5 完成后将 topic 相关视图的契约追加到 `console-api-contract.md`。
- 写入端点契约（外部生产方向 PCE 写入）：见 `docs/WRITE_CONTRACT.md`，不在本 step 范围内。

### Not Doing

- Console 侧代码实现：不在 PCE 仓库产出任何前端代码。
- direct chat、insight 面板、timeline 视图：不在 v0.1 范围内，契约文档中明确排除。
- OpenAPI 规范补充（如 `x-console-*` 扩展字段）：v0.1 阶段以 markdown 契约文档为准，FastAPI 自动生成的 OpenAPI schema 作为技术参考，不另行维护独立 OpenAPI overlay。

---

## 4. Design Decisions

### 4.1 契约文档形式与位置

契约文档输出为 `docs/v0.1/console-api-contract.md`，而非 OpenAPI overlay 或代码内注释。理由：

- 契约内容包含视图语义约定（如 null title 占位符文案约定、error state 显示规则），这类语义无法仅用 JSON Schema 表达。
- v0.1 阶段 API 变化频繁，markdown 文档更新成本低于维护两份 schema 格式。
- Console 项目作为契约消费方，以文档共识为准；后续若 Console 接入自动化契约测试工具，再评估是否引入 OpenAPI overlay。

`console-api-contract.md` 在 `docs/v0.1/` 目录下，与版本 overview 和 step 文档平级，反映其对当前版本的从属关系。当 v0.1 版本完成时，该文件随版本归档，v0.2 按需新建或继承。

### 4.2 字段缺口分析结论

对比 step-3 当前实现、`./step-3.md` §4.3 与 §8，以及三类视图所需字段：

**Conversation List 视图所需字段：**

| 视图所需 | step-3 API 字段 | 是否满足 |
|---|---|---|
| 唯一标识（用于导航至详情） | `ConversationSummary.id` | ✓ |
| 标题（支持 null） | `ConversationSummary.title` | ✓ |
| 平台标识 | `ConversationSummary.platform` | ✓ |
| 最后更新时间（排序依据与展示） | `ConversationSummary.updated_at` | ✓ |
| 总记录数（分页控件） | `ConversationListResponse.total` | ✓ |
| 当前页码 | `ConversationListResponse.page` | ✓ |
| 每页条数 | `ConversationListResponse.page_size` | ✓ |

所有字段满足，无缺口。

**Conversation Detail 视图所需字段：**

| 视图所需 | step-3 API 字段 | 是否满足 |
|---|---|---|
| 标题（页面标题栏） | `ConversationDetailResponse.title` | ✓ |
| 平台标识（来源标注） | `ConversationDetailResponse.platform` | ✓ |
| 对话起始时间 | `ConversationDetailResponse.started_at` | ✓ |
| 消息列表（按顺序） | `ConversationDetailResponse.messages` | ✓ |
| 消息角色（气泡样式区分） | `MessageResponse.role` | ✓ |
| 消息内容（正文展示） | `MessageResponse.content` | ✓ |
| 消息时间戳（支持 null） | `MessageResponse.timestamp` | ✓ |
| user → assistant 交替顺序保证 | step-3 §4.5 的排序策略 | ✓ |

所有字段满足，无缺口。

**Search Results 视图所需字段：**

| 视图所需 | step-3 API 字段 | 是否满足 |
|---|---|---|
| 跳转至 conversation detail 的标识 | `SearchResultItem.conversation_id` | ✓ |
| 标题（结果条目展示，支持 null） | `SearchResultItem.title` | ✓ |
| 匹配类型指示（标题匹配 vs 内容匹配） | `SearchResultItem.match_type` | ✓ |
| 内容匹配摘录（content 匹配时的预览） | `SearchResultItem.snippet` | ✓ |
| 来源标注 | `SearchResultItem.platform` | ✓ |
| 结果时间排序与展示 | `SearchResultItem.started_at` / `SearchResultItem.updated_at` | ✓ |
| 当前查询关键词回显 | `SearchResponse.query` | ✓ |
| 去重后结果总数 | `SearchResponse.total` | ✓ |

所有字段满足，无缺口。step-3 API 不需要任何修补即可满足三类视图的字段需求。

### 4.3 错误状态契约

PCE backend 异常时，Console 依据以下规则展示稳定状态：

| 场景 | PCE 返回 | Console 展示约定 |
|---|---|---|
| PCE 进程不可达（网络超时、拒绝连接） | 无响应 | 显示"记忆服务暂时不可用"占位状态，不崩溃 |
| PCE 返回 5xx | HTTP 500，`{ "detail": "Internal server error" }` | 同上，按离线状态处理 |
| PCE 返回 5xx 但 `detail` 字段存在 | 同上 | 不向用户展示 `detail` 字段内容 |
| Conversation 列表为空 | HTTP 200，`{ "items": [], "total": 0 }` | 显示空状态 UI（非错误），如"暂无历史对话" |
| Conversation 不存在 | HTTP 404，`{ "detail": "Conversation not found" }` | 导航回列表页或显示"对话不存在"提示 |
| 搜索无结果 | HTTP 200，`{ "results": [], "total": 0 }` | 显示"未找到相关对话"（非错误），不返回 404 |
| 搜索关键词为空 | HTTP 422，`{ "detail": "Search query must not be blank" }` | Console 应在提交前做客户端校验，避免触发此状态；若触发则提示"请输入搜索关键词" |

**契约约定：**
- PCE 的 5xx 响应体中 `detail` 字段为内部错误信息，不得被 Console 透传展示给用户。
- PCE 的 4xx 响应体中 `detail` 字段为业务语义说明，Console 可据此展示合适的用户提示，但不必逐字引用。
- HTTP 200 的空结果是正常业务状态，Console 不得将其处理为错误。

### 4.4 格式约定

以下约定确保 Console 与 PCE 在数据解析上无歧义：

| 类型 | 约定 |
|---|---|
| 时间戳 | ISO 8601 UTC 字符串，FastAPI 默认序列化（`2024-01-15T02:30:00Z`）；Console 按 UTC 解析后转本地时区显示 |
| null 时间戳 | `null` JSON 值；Console 对 null timestamp 的 MessageRecord 显示无时间标注 |
| null title | `null` JSON 值；Console 应为 null title 的 conversation 显示本地化占位文案（如"无标题对话"），而非渲染空字符串 |
| content | 原始字符串（Gemini HTML 导入时已去除 HTML 标签）；PCE v0.1 不声明 Markdown 语义，不提供格式标注；Console 可选择纯文本或 Markdown 渲染，但必须自行处理 escaping / sanitization |
| platform | 当前值域为 `gemini_web`；Console 不应硬编码此值为唯一合法值，以免 v0.2+ 新平台接入时需改动 Console |
| match_type | `"title"` 或 `"content"` 字面量；Console 据此展示不同的视觉高亮样式 |
| snippet | 最多 200 字符的纯文本片段，可能以 `...` 开头或结尾；Console 直接渲染，不需要进一步解析 |

### 4.5 契约文档结构

`docs/v0.1/console-api-contract.md` 包含以下章节：

1. **定位**：本契约适用范围、版本与有效期（v0.1 有效，v0.2+ 需重新确认或继承）。
2. **连接信息**：base URL 约定（本地开发默认 `http://localhost:8000`，生产环境由 Console 项目注入环境变量）；Content-Type 为 `application/json`；无认证（v0.1 本地部署，不引入 auth）。
3. **视图字段映射**（三节，各对应一个 API 端点）：列出 Console 依赖的字段、字段语义与 null 处理。
4. **错误状态契约**：与本文件 §4.3 一致的完整表格，加入 Console 展示示例文案建议。
5. **格式约定**：与本文件 §4.4 一致的汇总表。
6. **不在本契约内**：明确列出 v0.1 不支持的能力（topic 视图、direct chat、insight、写入端点），避免 Console 误用。

---

## 5. File and Module Impact

### 新增文件

```
docs/v0.1/
  console-api-contract.md    # Console 集成契约文档（本 step 的核心产出）
```

### 不修改文件

- `backend/`：step-4 的字段缺口分析表明 step-3 API 已满足三类视图需求，无需修改后端代码。
- `docs/v0.1/OVERVIEW.md`：无偏差产生，Appendix A 不需要新条目。
- `docs/v0.1/step-3.md`：无需修改。

---

## 6. Implementation Plan

### Phase 1 — 字段缺口分析（已内嵌于本文件）

字段缺口分析在本 step plan 的 §4.2 中完成。结论：step-3 当前实现满足所有视图字段需求，无需修补后端。

若 step-3 后续 review 修复导致实现与当前字段契约不一致（如字段名变更、null 行为差异），在该阶段以偏差记录方式更新本文件与契约文档。

### Phase 2 — 撰写契约文档

依照 §4.5 定义的结构撰写 `docs/v0.1/console-api-contract.md`：

1. 填写各视图的字段映射表，字段来源直接引用 step-3 当前实现与 step-3 §8 的 API 接口定义中的 JSON 字段路径（如 `items[].id`、`messages[].role`）。
2. 填写错误状态契约表，补充 Console 侧展示文案建议（参考 §4.3）。
3. 填写格式约定表（参考 §4.4）。
4. 明确标注"不在本契约内"章节，列出 v0.1 的能力边界。

### Phase 3 — 验证契约完整性

契约文档撰写完成后执行以下验证：

1. 逐项核对 Step DoD 四条：对照契约文档检查三类视图的字段覆盖；检查错误状态章节覆盖 PCE 离线、空数据、无搜索结果三种场景。
2. 对照 step-3 当前实现与 §8 中的示例 JSON 响应，逐字段确认契约文档中的字段路径描述无拼写或嵌套层级错误。
3. 如本地 PCE 服务与数据库可运行，使用真实 API 响应（`curl` 或 `/docs` UI）核对契约中的示例格式。

---

## 7. Constraints and Invariants

- 契约文档只描述 PCE 保证提供的字段与行为，不约束 Console 的内部实现（路由结构、组件命名、展示细节）。
- 契约文档不得约束 Console 使用特定框架或语言。
- 契约文档的格式约定（§4.4）对 PCE 具有约束力：若 step-3 代码实现的序列化格式与约定不符，应视为 step-3 的 bug，在 step-3 修复，不在 step-4 绕过。
- v0.1 契约不引入认证机制约定；Console 在 v0.1 内直接访问本地 PCE，不经过代理层。

---

## 8. Assumptions and Open Risks

- **假定：** step-3 当前实现将通过 review 并保持与 `./step-3.md` 的 JSON 示例一致；若 step-3 review 修复改变响应结构，应同步更新契约文档，不延期 step-4 产出。
- **假定：** Console 项目在 v0.1 阶段仅需列表、详情、搜索三类视图；若 Console 在集成时提出额外字段需求，以偏差记录方式在本文件中记录，并评估是否需要修改 step-3 API。
- **已知约束：** `content` 字段为原始字符串。Gemini 回复中可能包含 Markdown 语法（如代码块、列表），但 PCE 在 v0.1 不解析、不标注格式，也不保证其是合法 Markdown；Console 若选择 Markdown 渲染，需自行处理 escaping / sanitization。
- **已知约束：** 无认证机制意味着任何可访问 PCE 端口的进程均可调用 API；v0.1 仅限本地部署，该限制可接受；若 PCE 后续需要网络可达，须在对应版本引入认证约定。

---

## 9. Deviations

无。当前 step 计划与 `./OVERVIEW.md` 保持一致，字段缺口分析确认 step-3 当前实现无需修补，不需要向 Appendix A 追加 deviation 记录。
