from __future__ import annotations

from datetime import UTC, datetime

from feedback_agent.config import Config
from feedback_agent.models import Channel, FeedbackItem, Sentiment, Severity
from feedback_agent.pipeline import FeedbackAnalyzer
from feedback_agent.services.llm import LLMService


def make_feedback(content: str, language: str = "auto") -> FeedbackItem:
    now = datetime(2026, 3, 5, 10, 0, 0, tzinfo=UTC)
    return FeedbackItem(
        id="f-1",
        channel=Channel.reddit,
        external_id="e-1",
        thread_id="t-1",
        author="u",
        content=content,
        cleaned_content=content,
        created_at=now,
        fetched_at=now,
        language=language,
        source_channel="reddit",
        source_item_id="e-1",
        source_thread_id="t-1",
        source_link="https://example.com",
        raw_payload={},
        metadata={},
        dedupe_fingerprint=None,
        inserted_at=now,
    )


def test_pipeline_classifies_camera_crash_as_high():
    cfg = Config()
    analyzer = FeedbackAnalyzer(cfg, LLMService(cfg))
    fb = make_feedback("Camera crashes every time I switch to night mode.")

    result = analyzer.analyze(fb)

    assert result.module == "camera"
    assert result.sentiment == Sentiment.negative
    assert result.severity in {Severity.high, Severity.critical}


def test_pipeline_marks_boot_failure_as_p0():
    cfg = Config()
    analyzer = FeedbackAnalyzer(cfg, LLMService(cfg))
    fb = make_feedback("系统更新后无法开机，设备无法使用。")

    result = analyzer.analyze(fb)

    assert result.is_p0 is True
    assert result.p0_score >= cfg.p0_threshold
    assert result.language_detected == "zh"


def test_pipeline_creates_feature_task_signal():
    cfg = Config()
    analyzer = FeedbackAnalyzer(cfg, LLMService(cfg))
    fb = make_feedback("Feature request: please add histogram in pro camera mode.")
    result = analyzer.analyze(fb)

    should_create, rationale, priority = analyzer.should_create_task(result, fb.content)

    assert should_create is True
    assert "feature request" in rationale.lower()
    assert priority == 2
