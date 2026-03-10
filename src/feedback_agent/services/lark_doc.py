from __future__ import annotations

import json
from pathlib import Path

from ..config import Config
from .lark_client import LarkAPIClient


class LarkDocService:
    def __init__(self, config: Config, client: LarkAPIClient, output_dir: str = "outputs") -> None:
        self.config = config
        self.client = client
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def create_daily_doc(self, title: str, markdown_content: str) -> tuple[str, str]:
        # Fallback path for local development.
        if not self.client.has_credentials():
            path = self.output_dir / f"{title.replace(' ', '_')}.md"
            path.write_text(markdown_content, encoding="utf-8")
            return f"local://{path}", str(path)

        # Minimal API call placeholder. For production, replace with full doc block API.
        payload = {
            "title": title,
            "folder_token": self.config.lark_doc_folder_token,
            "content": markdown_content,
        }
        try:
            data = self.client.request("POST", "/open-apis/docx/v1/documents", payload)
            token = data.get("data", {}).get("document", {}).get("document_id", "")
            url = f"https://feishu.cn/docx/{token}" if token else ""
            return url or "", token or ""
        except Exception:
            path = self.output_dir / f"{title.replace(' ', '_')}.md"
            path.write_text(markdown_content, encoding="utf-8")
            return f"local://{path}", str(path)


class LarkDocCardPusher:
    def __init__(self, config: Config, client: LarkAPIClient, output_dir: str = "outputs") -> None:
        self.config = config
        self.client = client
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def push_daily_report_card(self, date_str: str, doc_url: str, summary: str) -> str:
        content = {
            "type": "template",
            "data": {
                "template_id": "daily_report_template",
                "template_variable": {
                    "date": date_str,
                    "doc_url": doc_url,
                    "summary": summary,
                },
            },
        }

        if not self.client.has_credentials() or not self.config.lark_card_receive_id:
            log = self.output_dir / "lark_doc_cards.jsonl"
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(content, ensure_ascii=False) + "\n")
            return f"mock_card_{date_str}"

        payload = {
            "receive_id": self.config.lark_card_receive_id,
            "msg_type": "interactive",
            "content": json.dumps(content, ensure_ascii=False),
        }
        path = f"/open-apis/im/v1/messages?receive_id_type={self.config.lark_card_receive_id_type}"
        data = self.client.request("POST", path, payload)
        return data.get("data", {}).get("message_id", "")
