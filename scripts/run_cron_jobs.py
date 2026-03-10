from __future__ import annotations

import argparse
from datetime import date, timedelta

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
    parser = argparse.ArgumentParser(description="Run scheduled jobs for feedback agent")
    parser.add_argument("job", choices=["sync", "analyze", "lark_sync", "daily_report", "all"])
    parser.add_argument("--window", type=int, default=120)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()

    orchestrator = build_orchestrator()
    cfg = Config()

    if args.job in {"sync", "all"}:
        reddit = RedditConnector(cfg)
        gmail = GmailConnector(cfg)
        print(orchestrator.sync_connector(Channel.reddit, reddit).model_dump())
        print(orchestrator.sync_connector(Channel.gmail, gmail).model_dump())

    if args.job in {"analyze", "all"}:
        print(orchestrator.run_analysis(window_minutes=args.window).model_dump())

    if args.job in {"lark_sync", "all"}:
        print(orchestrator.sync_lark_base(limit=args.limit))

    if args.job in {"daily_report", "all"}:
        report_date = (date.today() - timedelta(days=1)).isoformat()
        print(orchestrator.generate_daily_report(report_date).model_dump())


if __name__ == "__main__":
    main()
