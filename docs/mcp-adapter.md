# PCE MCP Server 适配层

> 状态:v0 设计冻结(2026-07-20)。上游共识见 `TODO.md` MCP 条目;读契约 `memory-api-contract.md`、写契约 `WRITE_CONTRACT.md` 均已冻结。

## 1. 定位与边界

在 PCE REST 契约之上包一层薄 MCP server,把记忆检索与来源回溯暴露给 MCP 客户端(Claude Code、Cowork 等)。

约束(沿承 TODO 共识):

- **零业务逻辑**:适配层只做"MCP 工具调用 ↔ REST 请求"的翻译与结果格式化;不触 DB、不持有权威数据、不缓存。
- **REST 契约唯一真源**:语义问题一律回到 `memory-api-contract.md` / `WRITE_CONTRACT.md` 解决,本文档不复述字段定义。
- **可随时删除**:独立模块 + optional dependency,删除不影响任何现有代码。

## 2. 形态选型

独立 **stdio** 进程(官方 `mcp` Python SDK / FastMCP),内部用 `httpx.AsyncClient` 调 PCE REST。

权衡:曾考虑 fastapi-mcp(挂进现有 FastAPI 进程,零样板)。弃选原因:工具 schema 由 OpenAPI 机械生成,LLM 使用体验差;与"可随时删除"的隔离性弱。stdio 独立进程是 MCP 客户端最通用的接入形态(command 拉起),代价是要求 PCE uvicorn 常驻——PCE 本就是常驻本地服务,可接受。

## 3. 工具集(v0 冻结)

| 工具 | 后端端点 | 说明 |
|---|---|---|
| `memory_search` | `GET /memory/search` | 参数 `q` 必填;`memory_type` / `source_system` / `limit` / `offset` 可选 |
| `memory_timeline` | `GET /memory/timeline` | 参数 `source_system` / `kind` / `project` / `occurred_from` / `occurred_to` / `limit` / `offset` 可选 |
| `memory_item_detail` | `GET /memory/items/{id}` | 来源回溯:返回 MemoryItem + events 序列 + evidence 描述符;`content` 超 8000 字符截断并标注 |
| `write_work_journal_event` | `POST /write/work_journal_event` | 需 `PCE_WRITE_TOKEN`;未配置时返回说明文本,不报错栈 |

不做(v0):`reading_signal` 写工具(那是 DID 的生产面,MCP 客户端无此场景);RawEvidence 原文读取(维持 `TODO.md` deferred,触发条件不变);资源(resources)/提示词(prompts)形态。

## 4. 实现约定

- 位置:`backend/app/mcp/server.py`;入口 `python -m app.mcp.server`(stdio)。
- 依赖:`pyproject.toml` optional group `mcp`(`mcp>=1.0`、`httpx>=0.27`);默认安装不引入。
- 配置:env `PCE_BASE_URL`(默认 `http://127.0.0.1:8000`)、`PCE_WRITE_TOKEN`(可选,写工具用)。
- 工具返回:紧凑 JSON 字符串(`ensure_ascii=False`),LLM 侧保真;错误(连接失败 / 404 / 422)返回带 `error` 字段的 JSON 文本,不抛异常栈。
- 可测性:HTTP 调用核心为接受注入 `httpx.AsyncClient` 的纯函数,MCP 工具装饰器薄包装;单测用 `httpx.MockTransport`,集成测试经 `ASGITransport` 直连 FastAPI app。

## 5. 客户端接入示例

Claude Code(`.mcp.json` 或 `claude mcp add`):

```json
{
  "mcpServers": {
    "pce-memory": {
      "command": "/Users/roseseal/workspace/my-projects/personal-context-engine/backend/.venv/bin/python",
      "args": ["-m", "app.mcp.server"],
      "cwd": "/Users/roseseal/workspace/my-projects/personal-context-engine/backend",
      "env": { "PCE_BASE_URL": "http://127.0.0.1:8000" }
    }
  }
}
```

前置:PCE dev server 已运行(`.venv/bin/python -m uvicorn app.main:app`);写工具另需 `PCE_WRITE_TOKEN`。
