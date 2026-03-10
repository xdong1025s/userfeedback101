from __future__ import annotations

from datetime import UTC, datetime

from feedback_agent.config import Config
from feedback_agent.models import AnalysisResult, Channel, FeedbackItem, Sentiment, Severity
from feedback_agent.services.reporting import DailyReportService


def _make_feedback(fid: str, content: str) -> FeedbackItem:
    now = datetime(2026, 3, 5, 10, 0, 0, tzinfo=UTC)
    return FeedbackItem(
        id=fid,
        channel=Channel.reddit,
        external_id=f"ext-{fid}",
        thread_id=f"th-{fid}",
        author="u",
        content=content,
        cleaned_content=content,
        created_at=now,
        fetched_at=now,
        language="en",
        source_channel="reddit",
        source_item_id=f"ext-{fid}",
        source_thread_id=f"th-{fid}",
        source_link="https://example.com",
        raw_payload={},
        metadata={},
        dedupe_fingerprint=None,
        inserted_at=now,
    )


def _make_analysis(fid: str, module: str, is_p0: bool = False) -> AnalysisResult:
    return AnalysisResult(
        feedback_id=fid,
        module=module,
        module_confidence=0.9,
        sentiment=Sentiment.negative,
        sentiment_confidence=0.8,
        severity=Severity.critical if is_p0 else Severity.high,
        summary="Camera crash when opening app",
        reply_draft="Thanks, we are checking",
        tags=[],
        confidence=0.88,
        p0_score=0.91 if is_p0 else 0.5,
        is_p0=is_p0,
        cluster_id=f"{module}-c1",
        language_detected="en",
        analyzed_at=datetime(2026, 3, 5, 10, 1, 30, tzinfo=UTC),
    )


def test_daily_deep_report_contains_sections_and_mentions(tmp_path):
    config = Config()
    service = DailyReportService(config, output_dir=str(tmp_path))

    day_items = [
        (_make_feedback("f-1", "Camera crash when opening app"), _make_analysis("f-1", "camera", is_p0=True)),
        (_make_feedback("f-2", "Battery drain issue"), _make_analysis("f-2", "battery", is_p0=False)),
    ]
    baseline_items = [
        (_make_feedback("f-3", "Old issue"), _make_analysis("f-3", "camera", is_p0=False)),
    ]
    clusters = [{"cluster_id": "camera-c1", "module": "camera", "summary": "camera crash", "item_count": 3}]

    path, content, summary = service.generate_deep_report("2026-03-05", day_items, baseline_items, clusters)

    assert "## 执行摘要" in content
    assert "## 趋势对比（D-1 vs D-7均值）" in content
    assert "## 聚类总结" in content
    assert "@imaging_owner" in content
    assert "P0" in content
    assert summary
    assert path.endswith("daily_report_20260305.md")
