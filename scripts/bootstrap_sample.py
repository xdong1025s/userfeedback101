from __future__ import annotations

from feedback_agent.config import Config
from feedback_agent.connectors.gmail_connector import GmailConnector
from feedback_agent.connectors.reddit_connector import RedditConnector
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


def build_orchestrator() -> FeedbackOrchestrator:
    config = Config()
    store = SQLiteStore()
    lark_client = LarkAPIClient(config)
    llm_service = LLMService(config)
    analyzer = FeedbackAnalyzer(config, llm_service)
    preprocessor = FeedbackPreprocessor()
    report_service = DailyReportService(config)
    card_service = LarkCardService(config, lark_client)
    approval_service = ApprovalService(store, analyzer, config, card_service)
    dispatch_service = DispatchService(store, ChannelReplyClient(config))
    lark_base_service = LarkBaseSyncService(config, lark_client)
    lark_doc_service = LarkDocService(config, lark_client)
    lark_doc_pusher = LarkDocCardPusher(config, lark_client)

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


def main() -> None:
    orchestrator = build_orchestrator()
    cfg = Config()

    reddit = RedditConnector(cfg)
    gmail = GmailConnector(cfg)

    print("Sync Reddit:", orchestrator.sync_connector(channel=Channel.reddit, connector=reddit).model_dump())
    print("Sync Gmail:", orchestrator.sync_connector(channel=Channel.gmail, connector=gmail).model_dump())

    analysis = orchestrator.run_analysis(window_minutes=24 * 60)
    print("Analysis:", analysis.model_dump())

    sync_result = orchestrator.sync_lark_base(limit=200)
    print("Lark Base Sync:", sync_result)

    report = orchestrator.generate_daily_report(report_date="2026-03-05")
    print("Daily Report:", report.markdown_path, report.doc_url)

    metrics = orchestrator.get_metrics()
    print("Metrics:", metrics.model_dump())


if __name__ == "__main__":
    main()
