from app.topics.config import TOPIC_DEFINITIONS
from app.topics.tagger import match_topic_ids


def test_match_topic_ids_matches_coding_keyword_case_insensitively():
    assert match_topic_ids("I need help with PYTHON code", TOPIC_DEFINITIONS) == ["coding"]


def test_match_topic_ids_matches_chinese_career_keyword():
    assert match_topic_ids("这次面试需要准备系统设计", TOPIC_DEFINITIONS) == ["career"]


def test_match_topic_ids_supports_multiple_topics():
    topic_ids = match_topic_ids(
        "machine learning interview preparation",
        TOPIC_DEFINITIONS,
    )

    assert topic_ids == ["ml-ai", "career"]


def test_match_topic_ids_returns_empty_list_without_matches():
    assert match_topic_ids("unrelated text with no configured keyword", TOPIC_DEFINITIONS) == []


def test_match_topic_ids_handles_empty_text():
    assert match_topic_ids("", TOPIC_DEFINITIONS) == []


def test_match_topic_ids_handles_special_characters():
    assert match_topic_ids("!!! python???", TOPIC_DEFINITIONS) == ["coding"]
