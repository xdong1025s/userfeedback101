from __future__ import annotations

from ..models import ApprovalTask, TaskStatus
from ..storage import SQLiteStore
from .channel_reply import ChannelReplyClient


class DispatchService:
    def __init__(self, store: SQLiteStore, channel_client: ChannelReplyClient) -> None:
        self.store = store
        self.channel_client = channel_client

    def send_task(self, task_id: str, max_attempts: int = 3) -> tuple[ApprovalTask | None, dict | None]:
        task = self.store.get_task(task_id)
        if not task:
            return None, None

        if task.status == TaskStatus.sent:
            return task, {"status": "already_sent"}

        if task.status != TaskStatus.approved:
            return task, {"status": "not_approved"}

        feedback = self.store.get_feedback(task.feedback_id)
        if not feedback:
            return task, {"status": "feedback_not_found"}

        last_error = None
        for attempt in range(1, max_attempts + 1):
            self.store.bump_task_send_attempt(task_id)
            try:
                payload = self.channel_client.send_reply(feedback, task.draft_reply)
                self.store.create_delivery_attempt(task_id, attempt, "success", payload, None)
                updated = self.store.update_task_status(task_id, TaskStatus.sent)
                self.store.log_event("task", task_id, "sent", payload)
                return updated, payload
            except Exception as exc:
                last_error = str(exc)
                self.store.create_delivery_attempt(
                    task_id,
                    attempt,
                    "failed",
                    {"feedback_id": feedback.id, "channel": feedback.channel.value},
                    last_error,
                )

        failed_task = self.store.update_task_status(task_id, TaskStatus.failed)
        self.store.log_event("task", task_id, "dispatch_failed", {"error": last_error})
        return failed_task, {"status": "failed", "error": last_error}
