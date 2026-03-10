from __future__ import annotations

import json
from pathlib import Path

from ..config import Config
from ..models import AnalysisResult, FeedbackItem
from .lark_client import LarkAPIClient


class LarkBaseSyncService:
    def __init__(self, config: Config, client: LarkAPIClient, output_dir: str = "outputs") -> None:
        self.config = config
        self.client = client
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.mock_log = self.output_dir / "lark_base_sync.jsonl"

    def upsert_feedback(self, feedback: FeedbackItem, analysis: AnalysisResult) -> tuple[bool, str | None, str | None]:
        fields = {
            "feedback_id": feedback.id,
            "channel": feedback.channel.value,
            "external_id": feedback.external_id,
            "created_at": feedback.created_at.isoformat(),
            "author": feedback.author,
            "content": feedback.cleaned_content or feedback.content,
            "module": analysis.module,
            "owner": self.config.owner_for_module(analysis.module),
            "sentiment": analysis.sentiment.value,
            "severity": analysis.severity.value,
            "is_p0": analysis.is_p0,
            "summary": analysis.summary,
            "draft_reply": analysis.reply_draft,
            "status": "analyzed",
            "source_link": feedback.source_link,
        }

        if not (
            self.client.has_credentials()
            and self.config.lark_base_app_token
            and self.config.lark_base_table_id
        ):
            self._write_mock(fields)
            return True, f"mock_{feedback.id}", None

        payload = {"fields": fields}
        path = (
            f"/open-apis/bitable/v1/apps/{self.config.lark_base_app_token}/"
            f"tables/{self.config.lark_base_table_id}/records"
        )

        try:
            data = self.client.request("POST", path, payload)
            record_id = data.get("data", {}).get("record", {}).get("record_id")
            return True, record_id, None
        except Exception as exc:
            return False, None, str(exc)

    def _write_mock(self, fields: dict) -> None:
        with self.mock_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(fields, ensure_ascii=False) + "\n")
