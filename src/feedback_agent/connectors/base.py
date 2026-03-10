from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import RawFeedback


class FeedbackConnector(ABC):
    channel_name: str

    @abstractmethod
    def pull(self, since_cursor: str | None) -> tuple[list[RawFeedback], str | None]:
        """Pull normalized feedback records and return next cursor."""
