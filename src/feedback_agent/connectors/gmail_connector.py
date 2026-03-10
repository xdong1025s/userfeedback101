from __future__ import annotations

import base64
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from ..config import Config
from ..models import RawFeedback
from .base import FeedbackConnector
from .mock_connector import MockFileConnector


class GmailConnector(FeedbackConnector):
    channel_name = "gmail"

    def __init__(self, config: Config, mock_path: str = "data/gmail_mock_feed.json") -> None:
        self.config = config
        self.mock = MockFileConnector(self.channel_name, mock_path)

    def pull(self, since_cursor: str | None) -> tuple[list[RawFeedback], str | None]:
        if not self.config.can_use_gmail_api():
            return self.mock.pull(since_cursor)

        token = self._refresh_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        base_url = f"https://gmail.googleapis.com/gmail/v1/users/{self.config.gmail_user_id}"
        items: list[RawFeedback] = []
        newest = since_cursor

        with httpx.Client(timeout=20) as client:
            list_resp = client.get(
                f"{base_url}/messages",
                headers=headers,
                params={"q": self.config.gmail_query, "maxResults": 50},
            )
            list_resp.raise_for_status()
            messages = list_resp.json().get("messages", [])

            for msg in messages:
                msg_id = msg.get("id")
                if not msg_id:
                    continue

                detail_resp = client.get(
                    f"{base_url}/messages/{msg_id}",
                    headers=headers,
                    params={"format": "full"},
                )
                detail_resp.raise_for_status()
                detail = detail_resp.json()

                created_at = self._extract_created_at(detail)
                if since_cursor and created_at.isoformat() <= since_cursor:
                    continue

                content = self._extract_text(detail)
                headers_map = {
                    h.get("name", "").lower(): h.get("value", "")
                    for h in detail.get("payload", {}).get("headers", [])
                }

                item = RawFeedback(
                    source_channel=self.channel_name,
                    source_item_id=msg_id,
                    source_thread_id=detail.get("threadId"),
                    author=headers_map.get("from", "unknown"),
                    content=content,
                    created_at=created_at,
                    source_link=None,
                    raw_payload=detail,
                    fetched_at=datetime.now(UTC),
                    metadata={
                        "message_id": msg_id,
                        "thread_id": detail.get("threadId"),
                        "subject": headers_map.get("subject"),
                    },
                )
                items.append(item)
                newest = max(newest or item.created_at.isoformat(), item.created_at.isoformat())

        items.sort(key=lambda x: x.created_at)
        return items, newest

    def _refresh_access_token(self) -> str:
        if not (
            self.config.gmail_client_id
            and self.config.gmail_client_secret
            and self.config.gmail_refresh_token
        ):
            raise RuntimeError("Missing Gmail OAuth credentials")

        with httpx.Client(timeout=20) as client:
            resp = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": self.config.gmail_client_id,
                    "client_secret": self.config.gmail_client_secret,
                    "refresh_token": self.config.gmail_refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            resp.raise_for_status()
            token = resp.json().get("access_token")
            if not token:
                raise RuntimeError("Unable to refresh Gmail access token")
            return token

    def _extract_created_at(self, payload: dict[str, Any]) -> datetime:
        headers = payload.get("payload", {}).get("headers", [])
        date_str = ""
        for h in headers:
            if h.get("name", "").lower() == "date":
                date_str = h.get("value", "")
                break

        if date_str:
            try:
                dt = parsedate_to_datetime(date_str)
                if dt.tzinfo is None:
                    return dt.replace(tzinfo=UTC)
                return dt.astimezone(UTC)
            except Exception:
                pass

        internal_ms = payload.get("internalDate")
        if internal_ms:
            return datetime.fromtimestamp(int(internal_ms) / 1000, tz=UTC)

        return datetime.now(UTC)

    def _extract_text(self, payload: dict[str, Any]) -> str:
        data = payload.get("payload", {})
        body = data.get("body", {})
        raw_data = body.get("data")
        if raw_data:
            return self._decode_base64(raw_data)

        for part in data.get("parts", []):
            mime = part.get("mimeType", "")
            if mime in {"text/plain", "text/html"}:
                raw = part.get("body", {}).get("data")
                if raw:
                    return self._decode_base64(raw)

        return ""

    def _decode_base64(self, value: str) -> str:
        padded = value + "=" * (-len(value) % 4)
        try:
            return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="ignore")
        except Exception:
            return ""
