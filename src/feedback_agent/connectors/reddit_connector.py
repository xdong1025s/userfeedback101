from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from ..config import Config
from ..models import RawFeedback
from .base import FeedbackConnector
from .mock_connector import MockFileConnector


class RedditConnector(FeedbackConnector):
    channel_name = "reddit"

    def __init__(self, config: Config, mock_path: str = "data/reddit_mock_feed.json") -> None:
        self.config = config
        self.mock = MockFileConnector(self.channel_name, mock_path)

    def pull(self, since_cursor: str | None) -> tuple[list[RawFeedback], str | None]:
        if not self.config.can_use_reddit_api():
            return self.mock.pull(since_cursor)

        token = self._refresh_access_token()
        items: list[RawFeedback] = []
        newest = since_cursor

        for subreddit in self.config.reddit_subreddits:
            url = f"https://oauth.reddit.com/r/{subreddit}/new"
            headers = {
                "Authorization": f"Bearer {token}",
                "User-Agent": self.config.reddit_user_agent,
            }
            params: dict[str, Any] = {"limit": 50}

            with httpx.Client(timeout=20) as client:
                resp = client.get(url, headers=headers, params=params)
                resp.raise_for_status()
                data = resp.json()

            for child in data.get("data", {}).get("children", []):
                record = child.get("data", {})
                created = datetime.fromtimestamp(record.get("created_utc", 0), tz=UTC)
                if since_cursor and created.isoformat() <= since_cursor:
                    continue

                item = RawFeedback(
                    source_channel=self.channel_name,
                    source_item_id=record.get("id", ""),
                    source_thread_id=record.get("name"),
                    author=record.get("author", "unknown"),
                    content=record.get("selftext") or record.get("title") or "",
                    created_at=created,
                    source_link=f"https://reddit.com{record.get('permalink', '')}",
                    raw_payload=record,
                    fetched_at=datetime.now(UTC),
                    metadata={
                        "subreddit": record.get("subreddit"),
                        "permalink": record.get("permalink"),
                        "parent_id": record.get("parent_id"),
                    },
                )
                items.append(item)
                newest = max(newest or item.created_at.isoformat(), item.created_at.isoformat())

        items.sort(key=lambda x: x.created_at)
        return items, newest

    def _refresh_access_token(self) -> str:
        if not (
            self.config.reddit_client_id
            and self.config.reddit_client_secret
            and self.config.reddit_refresh_token
        ):
            raise RuntimeError("Missing Reddit OAuth credentials")

        with httpx.Client(timeout=20) as client:
            resp = client.post(
                "https://www.reddit.com/api/v1/access_token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self.config.reddit_refresh_token,
                },
                auth=(self.config.reddit_client_id, self.config.reddit_client_secret),
                headers={"User-Agent": self.config.reddit_user_agent},
            )
            resp.raise_for_status()
            payload = resp.json()
            token = payload.get("access_token")
            if not token:
                raise RuntimeError("Unable to refresh Reddit access token")
            return token
