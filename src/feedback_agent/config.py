from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class Config:
    def __init__(
        self,
        owners_path: str = "data/module_owners.json",
        owner_ids_path: str = "data/module_owner_ids.json",
        module_keywords_path: str = "data/module_keywords.json",
    ) -> None:
        self.owners_path = Path(owners_path)
        self.owner_ids_path = Path(owner_ids_path)
        self.module_keywords_path = Path(module_keywords_path)

        self.module_owners = self._load_json(self.owners_path)
        self.module_owner_ids = self._load_json(self.owner_ids_path)
        self.module_keywords = self._load_json(self.module_keywords_path)

        self.timezone = os.getenv("APP_TIMEZONE", "Asia/Shanghai")
        self.default_report_hour = int(os.getenv("DAILY_REPORT_HOUR", "8"))
        self.default_report_minute = int(os.getenv("DAILY_REPORT_MINUTE", "30"))

        self.openai_api_key = os.getenv("OPENAI_API_KEY")
        self.openai_model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

        self.reddit_client_id = os.getenv("REDDIT_CLIENT_ID")
        self.reddit_client_secret = os.getenv("REDDIT_CLIENT_SECRET")
        self.reddit_refresh_token = os.getenv("REDDIT_REFRESH_TOKEN")
        self.reddit_user_agent = os.getenv("REDDIT_USER_AGENT", "feedback-agent/0.2")
        self.reddit_subreddits = [s.strip() for s in os.getenv("REDDIT_SUBREDDITS", "nothing").split(",") if s.strip()]

        self.gmail_client_id = os.getenv("GMAIL_CLIENT_ID")
        self.gmail_client_secret = os.getenv("GMAIL_CLIENT_SECRET")
        self.gmail_refresh_token = os.getenv("GMAIL_REFRESH_TOKEN")
        self.gmail_user_id = os.getenv("GMAIL_USER_ID", "me")
        self.gmail_query = os.getenv("GMAIL_QUERY", "label:feedback newer_than:2d")

        self.lark_app_id = os.getenv("LARK_APP_ID")
        self.lark_app_secret = os.getenv("LARK_APP_SECRET")
        self.lark_base_app_token = os.getenv("LARK_BASE_APP_TOKEN")
        self.lark_base_table_id = os.getenv("LARK_BASE_TABLE_ID")
        self.lark_doc_folder_token = os.getenv("LARK_DOC_FOLDER_TOKEN")
        self.lark_card_receive_id = os.getenv("LARK_CARD_RECEIVE_ID")
        self.lark_card_receive_id_type = os.getenv("LARK_CARD_RECEIVE_ID_TYPE", "chat_id")
        self.lark_webhook_signing_secret = os.getenv("LARK_WEBHOOK_SIGNING_SECRET", "dev-signing-secret")

        self.sync_batch_size = int(os.getenv("SYNC_BATCH_SIZE", "100"))
        self.p0_threshold = float(os.getenv("P0_THRESHOLD", "0.8"))

    def _load_json(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def owner_for_module(self, module: str) -> str:
        return self.module_owners.get(module, "@pm_on_duty")

    def owner_open_id_for_module(self, module: str) -> str:
        return self.module_owner_ids.get(module, "ou_default_pm")

    def can_use_openai(self) -> bool:
        return bool(self.openai_api_key)

    def can_use_reddit_api(self) -> bool:
        return bool(self.reddit_client_id and self.reddit_client_secret and self.reddit_refresh_token)

    def can_use_gmail_api(self) -> bool:
        return bool(self.gmail_client_id and self.gmail_client_secret and self.gmail_refresh_token)

    def can_use_lark_api(self) -> bool:
        required = [
            self.lark_app_id,
            self.lark_app_secret,
            self.lark_base_app_token,
            self.lark_base_table_id,
        ]
        return all(bool(v) for v in required)
