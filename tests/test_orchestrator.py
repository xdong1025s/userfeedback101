from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from feedback_agent.config import Config
from feedback_agent.connectors.mock_connector import MockFileConnector
from feedback_agent.models import Channel
from feedback_agent.orchestrator import FeedbackOrchestrator
from feedback_agent.pipeline import FeedbackAnalyzer
from feedback_agent.services.approval import ApprovalService
from feedback_agent.services.channel_reply import ChannelReplyClient
from feedback_agent.services.dispatch import DispatchService
from feedback_agent.services.lark_base import LarkBaseSyncService
from feedback_agent.services.lark_card import LarkCardService
from feedback_agent.services.lark_client import LarkAPIClient
from feedback_agent.services.lark_doc import LarkDocCardPusher, LarkDocService
from feedback_agent.services.llm import LLMService
from feedback_agent.services.preprocess import FeedbackPreprocessor
from feedback_agent.services.reporting import DailyReportService
from feedback_agent.storage import SQLiteStore


def _build_orchestrator(tmp_path: Path) -> FeedbackOrchestrator:
    config = Config()
    store = SQLiteStore(db_path=str(tmp_path / "test.db"))
    lark_client = LarkAPIClient(config)
    llm_service = LLMService(config)
    analyzer = FeedbackAnalyzer(config, llm_service)
    preprocessor = FeedbackPreprocessor()
    report_service = DailyReportService(config, output_dir=str(tmp_path / "outputs"))
    card_service = LarkCardService(config, lark_client, output_dir=str(tmp_path / "outputs"))
    approval_service = ApprovalService(store, analyzer, config, card_service)
    dispatch_service = DispatchService(store, ChannelReplyClient(config))
    lark_base_service = LarkBaseSyncService(config, lark_client, output_dir=str(tmp_path / "outputs"))
    lark_doc_service = LarkDocService(config, lark_client, output_dir=str(tmp_path / "outputs"))
    lark_doc_pusher = LarkDocCardPusher(config, lark_client, output_dir=str(tmp_path / "outputs"))

    return FeedbackOrchestrator(
        config=config,
        store=store,
        analyzer=analyzer,
        preprocessor=preprocessor,
        report_service=report_service,
        approval_service=approval_service,
        dispatch_service=dispatch_service,
        lark_base_service=lark_base_service,
        lark_doc_service=lark_doc_service,
        lark_doc_pusher=lark_doc_pusher,
    )


def test_sync_analyze_and_metrics_flow(tmp_path):
    orchestrator = _build_orchestrator(tmp_path)

    sample = [
        {
            "source_channel": "reddit",
            "source_item_id": "x-1",
            "source_thread_id": "th-1",
            "author": "u1",
            "content": "系统更新后无法开机，无法使用。",
            "created_at": "2026-03-05T08:00:00+00:00",
            "source_link": "https://reddit.com/r/nothing/x1",
            "raw_payload": {},
            "fetched_at": "2026-03-05T08:01:00+00:00",
            "metadata": {}
        },
        {
            "source_channel": "reddit",
            "source_item_id": "x-2",
            "source_thread_id": "th-2",
            "author": "u1",
            "content": "系统更新后无法开机，无法使用。",
            "created_at": "2026-03-05T08:02:00+00:00",
            "source_link": "https://reddit.com/r/nothing/x2",
            "raw_payload": {},
            "fetched_at": "2026-03-05T08:03:00+00:00",
            "metadata": {}
        }
    ]

    source_file = tmp_path / "feed.json"
    source_file.write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
    connector = MockFileConnector("reddit", str(source_file))

    sync = orchestrator.sync_connector(Channel.reddit, connector)
    assert sync.pulled_count == 2
    assert sync.ingested_count == 1

    run = orchestrator.run_analysis(window_minutes=24 * 60)
    assert run.count == 1
    assert run.p0_count == 1

    sync_res = orchestrator.sync_lark_base(limit=20)
    assert sync_res["synced"] >= 1

    metrics = orchestrator.get_metrics()
    assert metrics.total_feedback_24h >= 1
    assert metrics.p0_24h >= 1
