# PCE Console API Contract

> **注意**：本契约属于 v0.1 数据地基阶段。在 v0.2 `step-4` 完成后，本契约将被 `memory-api-contract.md` 取代并归档。当前后端 API 仍基于此契约运行。

## 1. 定位

本文档定义 Personal Context Engine（PCE）向 Console Memory 界面提供的只读 HTTP API 契约。本文档长期维护，随功能迭代在原文件上追加或修订；版本变更记录在末尾的 §10 变更历史中。

本契约适用于以下 Console 视图：

- conversation list
- conversation detail
- search results
- topic views

本契约仅描述 PCE 保证提供的字段、响应格式与错误状态处理规则，不约束 Console 的内部路由结构、组件命名、状态管理方式或前端框架。

## 2. 连接信息

| 项目 | 约定 |
|---|---|
| 默认本地 base URL | `http://localhost:8000` |
| base URL 注入方式 | Console 项目通过环境变量或本地配置注入 |
| Content-Type | `application/json` |
| 认证 | 当前不引入认证机制；远程访问启用时在对应版本中补充 |
| API 风格 | 只读 REST API |
| Health check | `GET /healthz`；兼容 Console Settings 当前健康检查路径 `GET /health` |
| CORS | 允许本地 Console dev / Tauri origin 访问只读 GET API |

Console 不应在代码中硬编码生产或长期固定地址。当前默认本地访问 PCE；若后续版本允许网络访问，应在对应版本中补充认证与访问控制契约。

## 3. Conversation List

### Endpoint

```http
GET /conversations?page=<page>&page_size=<page_size>&platform=<platform>
```

### Query Parameters

| 参数 | 类型 | 默认值 | 约束 | 说明 |
|---|---|---|---|---|
| `page` | integer | `1` | `>= 1` | 页码，从 1 开始 |
| `page_size` | integer | `20` | `1..100` | 每页数量 |
| `platform` | string | 无 | 精确匹配 | 可选平台过滤，例如 `gemini_web` |

### Response Fields

| JSON path | 类型 | nullable | Console 用途 |
|---|---|---|---|
| `items` | array | no | conversation 列表数据源 |
| `items[].id` | string | no | 导航到 conversation detail 的唯一标识 |
| `items[].platform` | string | no | 来源标注 |
| `items[].source_conversation_id` | string | no | 源平台 conversation 标识，仅用于调试或来源追踪 |
| `items[].title` | string | yes | 列表标题；为 `null` 时由 Console 显示本地占位文案 |
| `items[].started_at` | string | yes | 起始时间展示 |
| `items[].updated_at` | string | yes | 更新时间展示与排序提示 |
| `items[].topic_ids` | array | no | 基础 topic 标识；运行 `pce-tag` 后用于列表页 topic 标签展示 |
| `total` | integer | no | 分页总数 |
| `page` | integer | no | 当前页码 |
| `page_size` | integer | no | 当前每页数量 |

### Empty State

当没有 conversation 时，PCE 返回 HTTP 200：

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20
}
```

Console 应将该状态展示为空状态，而不是错误状态。建议展示文案为"暂无历史对话"。

## 4. Conversation Detail

### Endpoint

```http
GET /conversations/{id}
```

### Response Fields

| JSON path | 类型 | nullable | Console 用途 |
|---|---|---|---|
| `id` | string | no | 当前 conversation 标识 |
| `platform` | string | no | 来源标注 |
| `source_conversation_id` | string | no | 源平台 conversation 标识，仅用于调试或来源追踪 |
| `title` | string | yes | 详情页标题；为 `null` 时由 Console 显示本地占位文案 |
| `started_at` | string | yes | 对话起始时间 |
| `updated_at` | string | yes | 对话最后更新时间 |
| `topic_ids` | array | no | 当前 conversation 所属基础 topic 标识 |
| `metadata` | object | no | 来源元数据；Console 可展示或隐藏 |
| `messages` | array | no | 消息列表，按 PCE 保证的回放顺序返回 |
| `messages[].id` | string | no | 消息唯一标识 |
| `messages[].role` | string | no | 消息角色，当前值为 `user` 或 `assistant` |
| `messages[].content` | string | no | 消息正文原始字符串 |
| `messages[].timestamp` | string | yes | 消息时间；为 `null` 时 Console 不显示时间标注 |
| `messages[].source_message_id` | string | yes | 源消息标识 |
| `messages[].topic_ids` | array | no | 基础 topic 标识；与所属 conversation 的 `topic_ids` 保持一致 |

### Ordering

PCE 保证 `messages` 已按 conversation 回放顺序返回。当前实现使用 `timestamp ASC NULLS LAST`、`role_order ASC`、`source_message_id ASC NULLS LAST` 排序，保证同一 timestamp 下 `user` 消息先于 `assistant` 消息。

Console 不应在客户端重新排序 `messages`，除非后续版本契约明确变更。

### Not Found

当 conversation 不存在时，PCE 返回 HTTP 404：

```json
{
  "detail": "Conversation not found"
}
```

Console 可导航回列表页，或展示"对话不存在"提示。该状态是业务状态，不应展示为 PCE 离线。

## 5. Search Results

### Endpoint

```http
GET /search?q=<keyword>&limit=<limit>&offset=<offset>
```

### Query Parameters

| 参数 | 类型 | 默认值 | 约束 | 说明 |
|---|---|---|---|---|
| `q` | string | 必填 | trim 后不能为空 | 搜索关键词 |
| `limit` | integer | `20` | `1..100` | 最多返回结果数 |
| `offset` | integer | `0` | `>= 0` | 偏移量 |

### Response Fields

| JSON path | 类型 | nullable | Console 用途 |
|---|---|---|---|
| `query` | string | no | 搜索关键词回显；PCE 返回 trim 后的值 |
| `results` | array | no | 去重后的 conversation 级搜索结果 |
| `results[].conversation_id` | string | no | 跳转到 conversation detail 的标识 |
| `results[].title` | string | yes | 搜索结果标题；为 `null` 时由 Console 显示本地占位文案 |
| `results[].platform` | string | no | 来源标注 |
| `results[].started_at` | string | yes | conversation 起始时间 |
| `results[].updated_at` | string | yes | conversation 最后更新时间 |
| `results[].match_type` | string | no | 当前值为 `title` 或 `content` |
| `results[].snippet` | string | yes | 内容匹配摘录；title 匹配时为 `null` |
| `results[].message_id` | string | yes | 内容匹配消息标识；title 匹配时为 `null` |
| `total` | integer | no | 去重后搜索结果总数 |

### Match Semantics

`GET /search` 返回 conversation 级结果。同一 conversation 同时匹配 title 与 content 时，PCE 保留 `match_type = "title"` 的结果。

`snippet` 是最多 200 字符的纯文本片段，可能以 `...` 开头或结尾。Console 可直接展示该片段，但不应将其视为完整 message 内容。

### Empty State

当无搜索结果时，PCE 返回 HTTP 200：

```json
{
  "query": "不存在的关键词",
  "results": [],
  "total": 0
}
```

Console 应将该状态展示为空搜索结果，而不是错误状态。建议展示文案为"未找到相关对话"。

### Blank Query

当 `q` 缺失时，FastAPI 返回默认 validation error。

当 `q` 存在但 trim 后为空时，PCE 返回 HTTP 422：

```json
{
  "detail": "Search query must not be blank"
}
```

Console 应在提交前进行客户端校验，避免触发该状态；若触发，可展示"请输入搜索关键词"。

## 6. 错误状态契约

| 场景 | PCE 返回 | Console 展示约定 |
|---|---|---|
| PCE 进程不可达，例如网络超时或拒绝连接 | 无响应 | 显示"记忆服务暂时不可用"占位状态，不崩溃 |
| PCE 返回 5xx | HTTP 500，`{ "detail": "Internal server error" }` | 按离线状态处理 |
| PCE 返回 5xx 且响应体包含 `detail` | HTTP 5xx | 不向用户透传 `detail` 内容 |
| Conversation 列表为空 | HTTP 200，`items = []`、`total = 0` | 显示空列表状态 |
| Conversation 不存在 | HTTP 404，`{ "detail": "Conversation not found" }` | 显示"对话不存在"或导航回列表 |
| 搜索无结果 | HTTP 200，`results = []`、`total = 0` | 显示空搜索结果 |
| 搜索关键词为空 | HTTP 422，`{ "detail": "Search query must not be blank" }` | 提示输入搜索关键词 |

PCE 的 5xx 响应体属于内部错误语义，Console 不得将其逐字展示给用户。PCE 的 4xx 响应体可作为业务状态判断依据，但 Console 不必逐字引用。

HTTP 200 的空结果是正常业务状态，Console 不得将其处理为错误。

## 7. 格式约定

| 类型 | 约定 |
|---|---|
| 时间戳 | ISO 8601 字符串，由 FastAPI 序列化；Console 按 UTC 解析后转本地时区显示 |
| `null` 时间戳 | JSON `null`；Console 不显示时间标注 |
| `null` title | JSON `null`；Console 显示本地占位文案，例如"无标题对话" |
| `content` | 原始字符串；PCE 当前不声明 Markdown 语义，不提供格式标注 |
| `platform` | 当前实现包含 `gemini_web`，Console 不应硬编码为唯一合法值 |
| `match_type` | 字面量 `title` 或 `content` |
| `snippet` | 纯文本片段，可能以 `...` 开头或结尾 |
| `metadata` | JSON object；字段内容可随导入来源变化，Console 不应依赖未在本文档列出的内部 key |

Console 若选择 Markdown 渲染 `content`，必须自行处理 escaping 与 sanitization。PCE 当前不保证 `content` 是合法 Markdown，也不提供 HTML 安全标记。

## 8. Topic Views

### GET /topics

```http
GET /topics
```

#### Response Fields

| JSON path | 类型 | nullable | Console 用途 |
|---|---|---|---|
| `topics` | array | no | topic 列表数据源 |
| `topics[].id` | string | no | 跳转到 topic conversation list 的标识 |
| `topics[].name` | string | no | topic 展示名 |
| `topics[].description` | string | yes | topic 描述 |
| `topics[].conversation_count` | integer | no | topic 下 conversation 数量 |

`topics` 按 `conversation_count DESC` 排序；count 相同时按 `name ASC` 排序。

### GET /topics/{id}/conversations

```http
GET /topics/{id}/conversations?page=<page>&page_size=<page_size>
```

该端点复用 `GET /conversations` 的 `ConversationListResponse` 响应格式。

| JSON path | 类型 | nullable | Console 用途 |
|---|---|---|---|
| `items` | array | no | topic 下的 conversation 列表 |
| `items[].id` | string | no | 导航到 conversation detail 的唯一标识 |
| `items[].platform` | string | no | 来源标注 |
| `items[].source_conversation_id` | string | no | 源平台 conversation 标识，仅用于调试或来源追踪 |
| `items[].title` | string | yes | 列表标题；为 `null` 时由 Console 显示本地占位文案 |
| `items[].started_at` | string | yes | 起始时间展示 |
| `items[].updated_at` | string | yes | 更新时间展示与排序提示 |
| `items[].topic_ids` | array | no | 当前 conversation 所属基础 topic 标识 |
| `total` | integer | no | 分页总数 |
| `page` | integer | no | 当前页码 |
| `page_size` | integer | no | 当前每页数量 |

Topic 不存在时，PCE 返回 HTTP 404：

```json
{
  "detail": "Topic not found"
}
```

Topic 存在但没有 conversation 时，PCE 返回 HTTP 200：

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20
}
```

Console 应将空 topic conversation list 展示为空状态，而不是错误状态。

## 9. 不在本契约内

以下能力不属于当前契约：

- direct chat
- insight 面板
- timeline 视图
- 向 PCE 写入外部事件的端点契约
- Console 前端实现细节
- 认证、授权与远程访问控制

外部生产方向 PCE 写入契约由 `WRITE_CONTRACT.md` 管理，不在本文档中定义。

## 10. 变更历史

| 版本 | 日期 | 变更摘要 |
|---|---|---|
| v0.1 | 2026-05 | 初始版本：conversations、search、topics 三类视图契约；`pce-tag` topic 标注支持 |
