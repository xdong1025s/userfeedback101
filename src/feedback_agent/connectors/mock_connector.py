from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from ..models import RawFeedback
from .base import FeedbackConnector


class MockFileConnector(FeedbackConnector):
    def __init__(self, channel_name: str, json_path: str) -> None:
        self.channel_name = channel_name
        self.path = Path(json_path)

    def pull(self, since_cursor: str | None) -> tuple[list[RawFeedback], str | None]:
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        items = [RawFeedback(**item) for item in payload]
        items.sort(key=lambda x: x.created_at)

        if since_cursor:
            try:
                cutoff = datetime.fromisoformat(since_cursor)
                items = [x for x in items if x.created_at > cutoff]
            except ValueError:
                pass

        next_cursor = items[-1].created_at.isoformat() if items else since_cursor
        if not next_cursor:
            next_cursor = datetime.now(UTC).isoformat()
        return items, next_cursor
