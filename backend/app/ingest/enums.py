"""开放枚举推荐值登记。

这些常量不在 DB 层 CHECK 约束中；新值应在引入它的 step 文档中登记并追加到此文件。
"""

RECOMMENDED_SOURCE_TYPES: tuple[str, ...] = (
    "ai_conversation",
    "mb_payload",
    "lp_episode",
    "did_event",
    "task_event",
    "diary",
)

RECOMMENDED_SOURCE_SYSTEMS: tuple[str, ...] = (
    "gemini_web",
    "chatgpt",
    "claude",
    "did",
    "console_tasks",
    "pce",
)

RECOMMENDED_SOURCE_EVENT_KINDS: tuple[str, ...] = (
    "conversation_turn",
    "gemini_activity",
    "reading_signal",
    "work_journal_event",
)

RECOMMENDED_MEMORY_TYPES: tuple[str, ...] = (
    "conversation",
    "diary_entry",
    "reading_signal",
    "work_journal",
    "personal_record",
)
