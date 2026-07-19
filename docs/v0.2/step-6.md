---
step: step-6
title: Topic 标注迁移到 MemoryItem
version: v0.2
status: completed
last_updated: 2026-07-20
derives_from: ./OVERVIEW.md#step-6--topic-标注迁移到-memoryitem
---

> 执行状态：completed（2026-07-20，起草与实现同日完成）。全量 239 passed / 11 skipped；
> 主库真实验收：7301 条 MemoryItem 打标，6048 tagged / 1253 untagged（83%），
> 新端点 `GET /memory/topics`、`GET /memory/topics/{id}/items` 对真实数据冒烟通过。

# step-6 — Topic 标注迁移到 MemoryItem

## 1. Step Anchor

锁定自 `docs/v0.2/OVERVIEW.md` 的 step-6 条目，原文不复述。

- **Objective:** 把 v0.1 的 Topic 规则迁移到新 schema，针对 `MemoryItem` 打标，并保证 Topic API 在新契约下可工作。
- **DoD anchors:**
  1. v0.1 Topic 规则在新 schema 上工作；`MemoryItem.topic_ids` 可由 `pce-tag` 写入。
  2. `GET /topics` 与 `GET /topics/{id}/memory-items`（或等价端点）按新契约返回 `MemoryItemHit`。
  3. 跨平台的 `MemoryItem`（Gemini activity / ChatGPT conversation / Claude conversation）均可被打标。
- **Scope ceiling:** 不引入向量检索或 LLM；不引入 topic 自动聚类、GraphRAG-lite 或 topic 路由。

## 2. Current State

- `Topic` 表（`topics`）与代码内 `TOPIC_DEFINITIONS`（7 主题，关键词规则）自 v0.1 沿用，无需变更。
- `app/topics/tagger.py`：`match_topic_ids`（小写子串匹配）可直接复用；`tag_conversations` 写 v0.1 表，已被 legacy guard 阻止，需替换。
- `MemoryItem.topic_ids` 字段与 GIN 索引 step-1 已建；**无需新迁移**（OVERVIEW deliverable"对应迁移"在 step-1 已预置）。
- `SourceEvent.topic_ids` 字段存在但本步骤不写（见 §3）。
- 主库已有 7301 条真实 gemini_web `MemoryItem` 可做真实验收。

## 3. Scope Classification

| 项 | 分类 | 说明 |
|---|---|---|
| `SourceEvent.topic_ids` 打标 | not doing | DoD 只要求 MemoryItem；事件级 topic 无消费方 |
| v0.1 `/topics` 端点改造或移除 | not doing | 保持 deprecated 只读（契约 §10）；新端点走新路径 |
| topic 定义的 DB 管理界面 / CRUD API | not doing | 定义仍以 `config.py` 为真源、`pce-tag` upsert 进表 |
| 向量 / LLM / 自动聚类 | not doing | OVERVIEW scope ceiling |

## 4. Design Decisions

### 4.1 打标语义

- `pce-tag` 对**全部 `MemoryItem`** 重算：`full_text = title + " " + content + " " + summary`（None 视为空串），经 `match_topic_ids` 得到 `topic_ids`，**全量覆盖**写入。
- 与 step-5 写入端点 hint 的关系：writer 仅在 insert 时落 hint 且更新不覆盖；`pce-tag` 是 `topic_ids` 的**权威写入方**，重跑幂等（相同输入产生相同标注）。hint 仅在该条目从未被 `pce-tag` 处理时可见。
- 规则本体（`match_topic_ids`、`TOPIC_DEFINITIONS`、`upsert_topics`）不改动——DoD #1"v0.1 规则在新 schema 上工作"的字面兑现。

### 4.2 CLI 改造

`app/cli/tag_cmd.py`：`tag_conversations` 调用替换为新的 `tag_memory_items(session, dry_run)`（`app/topics/tagger.py` 内新增，返回同形 `TaggingResult`）。批处理逐条 UPDATE、单次 commit；输出文案从 conversations 改为 memory items。v0.1 的 `tag_conversations` 保留不删（与 v0.1 读端点同进退，物理移除挂 v0.3 backup 窗口决策）。

### 4.3 新 Topic 端点（挂 `/memory` 家族）

| 端点 | 说明 |
|---|---|
| `GET /memory/topics` | 全部 topic + `memory_item_count`（按 `MemoryItem.topic_ids` 统计）；排序 count DESC → name ASC |
| `GET /memory/topics/{topic_id}/items` | 该 topic 下的 MemoryItem 列表，`limit`/`offset` 分页（默认 20，1..100/≥0），排序与 memory search 一致（`occurred_at DESC NULLS LAST → updated_at DESC → id ASC`）；topic 不存在 → 404 `{"detail": "Topic not found"}` |

响应条目为 `TopicMemoryItemHit`：与 `MemoryItemHit` 同形但**无 `match_type`**（无命中词语义），`snippet` 取 `summary` 前 200 字符（`summary` 为 `null` 时 `snippet` 为 `null`，不从 content 合成）。响应含 `total` / `limit` / `offset` 回显。

新文件 `app/api/memory_topics.py` + schema 追加于 `app/schemas/topic.py`；不动 v0.1 `/topics`。

### 4.4 契约文档

`memory-api-contract.md` §9 从占位改为正式章节（两端点的参数、响应字段、排序、错误状态），§10 表格中 `/topics` 的替代端点同步指向新路径,变更历史追加一行。

## 5. File & Module Impact

新建：`backend/app/api/memory_topics.py`、`backend/tests/topics/test_memory_topics_api.py`、`backend/tests/topics/test_tag_memory_items.py`。

修改：`app/topics/tagger.py`（新增 `tag_memory_items`）、`app/cli/tag_cmd.py`、`app/schemas/topic.py`（新增 `TopicMemoryItemHit` / 两个响应模型）、`app/main.py`（挂载新 router）、`docs/memory-api-contract.md` §9/§10。

不动：`app/topics/config.py`、`app/models/topic.py`、v0.1 `/topics` 端点与 schema。

## 6. Test Plan

- `test_tag_memory_items.py`（DB）：跨 `source_system`（gemini_web / chatgpt / claude 合成数据）打标命中；无关键词命中 → `topic_ids = []`；重跑幂等；覆盖既有 hint；dry-run 不写。
- `test_memory_topics_api.py`（DB）：topics 列表 count 正确且排序稳定；`{id}/items` 分页 / 排序 / 404 / 空列表;`snippet` 截断与 null 语义。
- 契约一致性：§9 文档端点存在于 OpenAPI（并入现有 doc 一致性测试思路，轻量断言）。
- 真实验收：主库 7301 条打标，报告 tagged/untagged 分布。

## 7. Step DoD Closure Map

1. 规则迁移 + `pce-tag` 写 `MemoryItem.topic_ids` → §4.1 / §4.2 + `test_tag_memory_items.py`。
2. 新契约 Topic 端点返回 hit → §4.3 / §4.4 + `test_memory_topics_api.py`。
3. 跨平台打标 → §6 跨 source_system 测试用例。

## 8. Deviations

- 端点路径取 `GET /memory/topics` / `GET /memory/topics/{id}/items`，属 OVERVIEW"或等价端点"允许范围。
- `TopicMemoryItemHit` 不含 `match_type`：`MemoryItemHit` 的该字段在 topic 场景无语义；契约 §9 显式说明两者同源异形。
