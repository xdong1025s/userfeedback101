from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..config import Config
from ..models import AnalysisResult, ApprovalTask, FeedbackItem, TaskStatus, TaskType
from ..pipeline import FeedbackAnalyzer
from ..storage import SQLiteStore
from .lark_card import LarkCardService


class ApprovalService:
    def __init__(
        self,
        store: SQLiteStore,
        analyzer: FeedbackAnalyzer,
        config: Config,
        card_service: LarkCardService,
    ) -> None:
        self.store = store
        self.analyzer = analyzer
        self.config = config
        self.card_service = card_service

    def generate_tasks_for_records(
        self,
        analyzed_records: list[tuple[FeedbackItem, AnalysisResult]],
    ) -> list[ApprovalTask]:
        created: list[ApprovalTask] = []
        for feedback, analysis in analyzed_records:
            should_create, rationale, priority = self.analyzer.should_create_task(
                analysis, feedback.cleaned_content or feedback.content
            )
            if not should_create:
                continue

            existing = self.store.find_task_by_feedback(feedback.id)
            if existing:
                continue

            owner = self.config.owner_for_module(analysis.module)
            owner_id = self.config.owner_open_id_for_module(analysis.module)
            task_type = self._task_type_for_analysis(analysis)
            deadline = datetime.now(UTC) + timedelta(hours=2) if analysis.is_p0 else None

            task = self.store.create_approval_task(
                feedback_id=feedback.id,
                task_type=task_type,
                owner=owner,
                target_channel=feedback.channel,
                target_owner_id=owner_id,
                priority=priority,
                trigger_reason="p0_detected" if analysis.is_p0 else "quality_feedback",
                rationale=rationale,
                draft_reply=analysis.reply_draft,
                approval_deadline=deadline,
                channel_payload={
                    "channel": feedback.channel.value,
                    "external_id": feedback.external_id,
                    "thread_id": feedback.thread_id,
                    "source_thread_id": feedback.source_thread_id,
                },
            )
            created.append(task)
            self.store.log_event("task", task.id, "created", task.model_dump(mode="json"))

        return created

    def push_pending_cards(self) -> list[str]:
        message_ids: list[str] = []
        for task in self.store.list_pending_tasks_without_card():
            feedback = self.store.get_feedback(task.feedback_id)
            analysis = self.store.get_analysis(task.feedback_id)
            if not feedback or not analysis:
                continue

            message_id = self.card_service.send_p0_card(task, feedback, analysis)
            self.store.update_task_status(task.id, TaskStatus.pending, card_message_id=message_id)
            message_ids.append(message_id)
            self.store.log_event("task", task.id, "card_sent", {"message_id": message_id})

        return message_ids

    def apply_card_action(
        self,
        task_id: str,
        action: str,
        revised_reply: str | None,
    ) -> ApprovalTask | None:
        if action == "ignore":
            task = self.store.update_task_status(task_id, TaskStatus.rejected)
            if task:
                self.store.log_event("task", task_id, "card_rejected", {"action": action})
            return task

        if action in {"send", "modify_and_send"}:
            task = self.store.update_task_status(
                task_id,
                TaskStatus.approved,
                updated_reply=revised_reply,
            )
            if task:
                self.store.log_event("task", task_id, "card_approved", {"action": action})
            return task

        return None

    def _task_type_for_analysis(self, analysis: AnalysisResult) -> TaskType:
        if analysis.is_p0 or analysis.severity.value in {"critical", "high"}:
            return TaskType.bug_response
        if "intent:feature_request" in analysis.tags:
            return TaskType.feature_response
        return TaskType.engagement_response
