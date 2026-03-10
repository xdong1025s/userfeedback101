from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path

from ..config import Config
from ..models import AnalysisResult, ApprovalTask, FeedbackItem
from .lark_client import LarkAPIClient


class LarkCardService:
    def __init__(self, config: Config, client: LarkAPIClient, output_dir: str = "outputs") -> None:
        self.config = config
        self.client = client
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.mock_log = self.output_dir / "lark_cards.jsonl"

    def send_p0_card(self, task: ApprovalTask, feedback: FeedbackItem, analysis: AnalysisResult) -> str:
        card_payload = {
            "task_id": task.id,
            "owner": task.owner,
            "severity": analysis.severity.value,
            "is_p0": analysis.is_p0,
            "summary": analysis.summary,
            "source": feedback.source_link,
            "original": (feedback.cleaned_content or feedback.content)[:300],
            "draft": task.draft_reply,
            "buttons": ["send", "modify_and_send", "ignore"],
        }

        if not self.client.has_credentials() or not self.config.lark_card_receive_id:
            with self.mock_log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(card_payload, ensure_ascii=False) + "\n")
            return f"mock_msg_{task.id}"

        content = {
            "type": "template",
            "data": {
                "template_id": "p0_feedback_template",
                "template_variable": card_payload,
            },
        }

        payload = {
            "receive_id": self.config.lark_card_receive_id,
            "msg_type": "interactive",
            "content": json.dumps(content, ensure_ascii=False),
        }
        path = f"/open-apis/im/v1/messages?receive_id_type={self.config.lark_card_receive_id_type}"
        data = self.client.request("POST", path, payload)
        return data.get("data", {}).get("message_id", "")

    def verify_signature(self, body: bytes, timestamp: str, signature: str) -> bool:
        if not timestamp or not signature:
            return False

        try:
            ts = int(timestamp)
        except ValueError:
            return False

        now = int(datetime.now(UTC).timestamp())
        if abs(now - ts) > 300:
            return False

        base = f"{timestamp}.{body.decode('utf-8')}".encode("utf-8")
        expect = hmac.new(
            self.config.lark_webhook_signing_secret.encode("utf-8"),
            base,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expect, signature)
