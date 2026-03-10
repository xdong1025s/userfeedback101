from __future__ import annotations

import base64
from datetime import UTC, datetime

import httpx

from ..config import Config
from ..models import Channel, FeedbackItem


class ChannelReplyClient:
    """Channel dispatch adapter with real API path and mock fallback."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def send_reply(self, feedback: FeedbackItem, reply_text: str) -> dict:
        if feedback.channel == Channel.reddit:
            return self._send_reddit_reply(feedback, reply_text)
        if feedback.channel == Channel.gmail:
            return self._send_gmail_reply(feedback, reply_text)
        return self._mock_response(feedback, reply_text)

    def _send_reddit_reply(self, feedback: FeedbackItem, reply_text: str) -> dict:
        if not self.config.can_use_reddit_api():
            return self._mock_response(feedback, reply_text)

        token = self._refresh_reddit_access_token()
        thing_id = feedback.source_thread_id or feedback.external_id
        with httpx.Client(timeout=20) as client:
            resp = client.post(
                "https://oauth.reddit.com/api/comment",
                headers={
                    "Authorization": f"Bearer {token}",
                    "User-Agent": self.config.reddit_user_agent,
                },
                data={"thing_id": thing_id, "text": reply_text},
            )
            resp.raise_for_status()
            payload = resp.json()

        return {
            "channel": feedback.channel.value,
            "external_id": feedback.external_id,
            "thread_id": feedback.thread_id,
            "sent_at": datetime.now(UTC).isoformat(),
            "status": "sent",
            "provider_payload": payload,
        }

    def _send_gmail_reply(self, feedback: FeedbackItem, reply_text: str) -> dict:
        if not self.config.can_use_gmail_api():
            return self._mock_response(feedback, reply_text)

        token = self._refresh_gmail_access_token()
        user_id = self.config.gmail_user_id
        thread_id = feedback.source_thread_id or feedback.thread_id
        raw_msg = self._build_gmail_raw_message(feedback.author, reply_text)

        with httpx.Client(timeout=20) as client:
            resp = client.post(
                f"https://gmail.googleapis.com/gmail/v1/users/{user_id}/messages/send",
                headers={"Authorization": f"Bearer {token}"},
                json={"raw": raw_msg, "threadId": thread_id},
            )
            resp.raise_for_status()
            payload = resp.json()

        return {
            "channel": feedback.channel.value,
            "external_id": feedback.external_id,
            "thread_id": thread_id,
            "sent_at": datetime.now(UTC).isoformat(),
            "status": "sent",
            "provider_payload": payload,
        }

    def _build_gmail_raw_message(self, to_email: str, body: str) -> str:
        msg = (
            f"To: {to_email}\r\n"
            "Subject: Re: User Feedback\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n"
            f"{body}\r\n"
        )
        return base64.urlsafe_b64encode(msg.encode("utf-8")).decode("utf-8").rstrip("=")

    def _refresh_reddit_access_token(self) -> str:
        with httpx.Client(timeout=20) as client:
            resp = client.post(
                "https://www.reddit.com/api/v1/access_token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self.config.reddit_refresh_token,
                },
                auth=(self.config.reddit_client_id or "", self.config.reddit_client_secret or ""),
                headers={"User-Agent": self.config.reddit_user_agent},
            )
            resp.raise_for_status()
            token = resp.json().get("access_token")
            if not token:
                raise RuntimeError("Unable to refresh Reddit access token")
            return token

    def _refresh_gmail_access_token(self) -> str:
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

    def _mock_response(self, feedback: FeedbackItem, reply_text: str) -> dict:
        return {
            "channel": feedback.channel.value,
            "external_id": feedback.external_id,
            "thread_id": feedback.thread_id,
            "sent_at": datetime.now(UTC).isoformat(),
            "reply_preview": reply_text[:160],
            "status": "mock_sent",
        }
