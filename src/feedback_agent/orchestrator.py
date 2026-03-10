from __future__ import annotations

from datetime import UTC, date, datetime

from .config import Config
from .connectors.base import FeedbackConnector
from .models import (
    AnalysisRunResponse,
    CardActionRequest,
    Channel,
    ConnectorSyncResponse,
    DailyReportResponse,
    FeedbackIn,
    OpsMetricsResponse,
    RawFeedback,
    TaskStatus,
)
from .pipeline import FeedbackAnalyzer
from .services.approval import ApprovalService
from .services.dispatch import DispatchService
from .services.lark_base import LarkBaseSyncService
from .services.lark_doc import LarkDocCardPusher, LarkDocService
from .services.preprocess import FeedbackPreprocessor
from .services.reporting import DailyReportService
from .storage import SQLiteStore


class FeedbackOrchestrator:
    def __init__(
        self,
        config: Config,
        store: SQLiteStore,
        analyzer: FeedbackAnalyzer,
        preprocessor: FeedbackPreprocessor,
        report_service: DailyReportService,
        approval_service: ApprovalService,
        dispatch_service: DispatchService,
        lark_base_service: LarkBaseSyncService,
        lark_doc_service: LarkDocService,
        lark_doc_pusher: LarkDocCardPusher,
    ) -> None:
        self.config = config
        self.store = store
        self.analyzer = analyzer
        self.preprocessor = preprocessor
        self.report_service = report_service
        self.approval_service = approval_service
        self.dispatch_service = dispatch_service
        self.lark_base_service = lark_base_service
        self.lark_doc_service = lark_doc_service
        self.lark_doc_pusher = lark_doc_pusher

    def sync_connector(self, channel: Channel, connector: FeedbackConnector) -> ConnectorSyncResponse:
        since_cursor = self.store.get_ingestion_cursor(channel.value)
        raw_items, next_cursor = connector.pull(since_cursor)

        ingested_count = 0
        for raw in raw_items:
            if self._ingest_raw_feedback(channel, raw):
                ingested_count += 1

        self.store.set_ingestion_cursor(channel.value, next_cursor)
        self.store.log_event(
            "connector",
            channel.value,
            "sync",
            {
                "since_cursor": since_cursor,
                "next_cursor": next_cursor,
                "pulled_count": len(raw_items),
                "ingested_count": ingested_count,
            },
        )
        return ConnectorSyncResponse(
            channel=channel.value,
            pulled_count=len(raw_items),
            ingested_count=ingested_count,
            cursor=next_cursor,
        )

    def run_analysis(self, window_minutes: int = 120) -> AnalysisRunResponse:
        pending = self.store.list_unanalyzed_feedback(window_minutes=window_minutes)
        analyzed_ids: list[str] = []
        p0_count = 0

        for feedback in pending:
            analysis = self.analyzer.analyze(feedback)
            self.store.upsert_analysis(analysis)
            analyzed_ids.append(feedback.id)
            if analysis.is_p0:
                p0_count += 1
            self.store.log_event("feedback", feedback.id, "analyzed", analysis.model_dump(mode="json"))

        analyzed_records = [
            (self.store.get_feedback(fid), self.store.get_analysis(fid))
            for fid in analyzed_ids
        ]
        records = [(f, a) for f, a in analyzed_records if f is not None and a is not None]
        self.approval_service.generate_tasks_for_records(records)
        self.approval_service.push_pending_cards()

        return AnalysisRunResponse(count=len(analyzed_ids), feedback_ids=analyzed_ids, p0_count=p0_count)

    def sync_lark_base(self, limit: int = 100) -> dict:
        rows = self.store.list_unsynced_for_lark(limit)
        synced = 0
        failed = 0

        for feedback, analysis in rows:
            ok, record_id, error = self.lark_base_service.upsert_feedback(feedback, analysis)
            if ok:
                self.store.mark_lark_synced(feedback.id, "synced", base_record_id=record_id)
                synced += 1
            else:
                self.store.mark_lark_synced(feedback.id, "failed", sync_error=error)
                failed += 1

        return {"synced": synced, "failed": failed}

    def handle_card_action(self, payload: CardActionRequest) -> dict:
        idem_key = f"{payload.task_id}:{payload.action_id}"
        if not self.store.reserve_callback_idempotency_key(idem_key):
            return {"status": "duplicate", "task_id": payload.task_id}

        task = self.approval_service.apply_card_action(
            task_id=payload.task_id,
            action=payload.action,
            revised_reply=payload.revised_reply,
        )
        if not task:
            return {"status": "invalid_action", "task_id": payload.task_id}

        if payload.action in {"send", "modify_and_send"}:
            sent_task, dispatch_payload = self.dispatch_service.send_task(payload.task_id)
            return {
                "status": "sent" if sent_task and sent_task.status == TaskStatus.sent else "dispatch_failed",
                "task": sent_task.model_dump(mode="json") if sent_task else None,
                "dispatch": dispatch_payload,
            }

        return {"status": "ignored", "task": task.model_dump(mode="json")}

    def dispatch_send(self, task_id: str) -> dict:
        task, payload = self.dispatch_service.send_task(task_id)
        if not task:
            return {"status": "not_found"}
        return {"status": task.status.value, "task": task.model_dump(mode="json"), "dispatch": payload}

    def generate_daily_report(self, report_date: str | None = None) -> DailyReportResponse:
        target_date = report_date or date.today().isoformat()
        day_items = self.store.list_analyzed_feedback(date_str=target_date)

        start_7d = (datetime.fromisoformat(target_date).date() - date.resolution * 7).isoformat()
        baseline_items = []
        for i in range(1, 8):
            d = (datetime.fromisoformat(target_date).date() - date.resolution * i).isoformat()
            baseline_items.extend(self.store.list_analyzed_feedback(date_str=d))

        cluster_count: dict[str, dict] = {}
        for _, analysis in day_items:
            if not analysis.cluster_id:
                continue
            if analysis.cluster_id not in cluster_count:
                cluster_count[analysis.cluster_id] = {
                    "cluster_id": analysis.cluster_id,
                    "module": analysis.module,
                    "summary": analysis.summary,
                    "item_count": 0,
                }
            cluster_count[analysis.cluster_id]["item_count"] += 1

        cluster_rows = list(cluster_count.values())
        for row in cluster_rows:
            self.store.upsert_cluster_result(
                cluster_id=row["cluster_id"],
                cluster_date=target_date,
                module=row["module"],
                summary=row["summary"],
                item_count=row["item_count"],
            )

        path, content, summary = self.report_service.generate_deep_report(
            report_date=target_date,
            day_items=day_items,
            baseline_items=baseline_items,
            cluster_rows=cluster_rows,
        )

        title = f"feedback_daily_{target_date}"
        doc_url, _doc_id = self.lark_doc_service.create_daily_doc(title=title, markdown_content=content)
        self.lark_doc_pusher.push_daily_report_card(target_date, doc_url or path, summary)

        self.store.log_event(
            "report",
            target_date,
            "generated",
            {"path": path, "doc_url": doc_url, "item_count": len(day_items)},
        )

        return DailyReportResponse(
            date=target_date,
            markdown_path=path,
            markdown_content=content,
            doc_url=doc_url,
        )

    def get_metrics(self) -> OpsMetricsResponse:
        stats = self.store.get_ops_metrics()
        return OpsMetricsResponse(timestamp=datetime.now(UTC), **stats)

    def _ingest_raw_feedback(self, channel: Channel, raw: RawFeedback) -> bool:
        pre = self.preprocessor.process(channel=channel.value, author=raw.author, text=raw.content)
        if self.store.has_dedupe_fingerprint(pre.fingerprint):
            self.store.log_event(
                "feedback",
                raw.source_item_id,
                "deduped_pre_ingest",
                {"fingerprint": pre.fingerprint, "source_channel": raw.source_channel},
            )
            return False

        feedback = FeedbackIn(
            channel=channel,
            external_id=raw.source_item_id,
            thread_id=raw.source_thread_id,
            author=raw.author,
            content=raw.content,
            cleaned_content=pre.cleaned_text,
            created_at=raw.created_at,
            fetched_at=raw.fetched_at,
            language=pre.language,
            source_channel=raw.source_channel,
            source_item_id=raw.source_item_id,
            source_thread_id=raw.source_thread_id,
            source_link=raw.source_link,
            raw_payload=raw.raw_payload,
            metadata=raw.metadata,
        )
        item = self.store.upsert_feedback(feedback)

        if not self.store.register_dedupe_fingerprint(pre.fingerprint, item.id):
            self.store.log_event(
                "feedback",
                item.id,
                "deduped",
                {"fingerprint": pre.fingerprint, "external_id": item.external_id},
            )
            return False

        self.store.set_feedback_fingerprint(item.id, pre.fingerprint)
        return True
