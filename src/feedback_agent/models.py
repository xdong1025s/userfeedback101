from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Channel(str, Enum):
    gmail = "gmail"
    reddit = "reddit"
    nothing_community = "nothing_community"
    google_play = "google_play"


class Sentiment(str, Enum):
    positive = "positive"
    neutral = "neutral"
    negative = "negative"


class Severity(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class TaskStatus(str, Enum):
    pending = "pending"
    approved = "approved"
    sent = "sent"
    rejected = "rejected"
    failed = "failed"


class TaskType(str, Enum):
    bug_response = "bug_response"
    feature_response = "feature_response"
    engagement_response = "engagement_response"


class RawFeedback(BaseModel):
    source_channel: str
    source_item_id: str
    source_thread_id: str | None = None
    author: str
    content: str
    created_at: datetime
    source_link: str | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    fetched_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class FeedbackIn(BaseModel):
    channel: Channel
    external_id: str = Field(..., description="Original channel item ID")
    thread_id: str | None = None
    author: str
    content: str
    cleaned_content: str | None = None
    created_at: datetime
    fetched_at: datetime | None = None
    language: str = "auto"
    source_channel: str | None = None
    source_item_id: str | None = None
    source_thread_id: str | None = None
    source_link: str | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class FeedbackItem(FeedbackIn):
    id: str
    dedupe_fingerprint: str | None = None
    inserted_at: datetime


class AnalysisResult(BaseModel):
    feedback_id: str
    module: str
    module_confidence: float = 0.0
    sentiment: Sentiment
    sentiment_confidence: float = 0.0
    severity: Severity
    summary: str
    reply_draft: str
    tags: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    p0_score: float = 0.0
    is_p0: bool = False
    cluster_id: str | None = None
    language_detected: str = "unknown"
    analyzed_at: datetime


class ApprovalTask(BaseModel):
    id: str
    feedback_id: str
    task_type: TaskType
    owner: str
    target_channel: Channel
    target_owner_id: str
    status: TaskStatus
    priority: int = 2
    trigger_reason: str
    rationale: str
    draft_reply: str
    card_message_id: str | None = None
    approval_deadline: datetime | None = None
    send_attempts: int = 0
    created_at: datetime
    updated_at: datetime


class ApproveTaskRequest(BaseModel):
    action: str = Field(..., description="approve|reject|modify_and_approve")
    revised_reply: str | None = None


class CardActionRequest(BaseModel):
    task_id: str
    action: str = Field(..., description="send|modify_and_send|ignore")
    action_id: str
    operator_id: str
    revised_reply: str | None = None


class DailyReportResponse(BaseModel):
    date: str
    markdown_path: str
    markdown_content: str
    doc_url: str | None = None


class ConnectorSyncResponse(BaseModel):
    channel: str
    pulled_count: int
    ingested_count: int
    cursor: str | None = None


class AnalysisRunResponse(BaseModel):
    count: int
    feedback_ids: list[str]
    p0_count: int


class OpsMetricsResponse(BaseModel):
    timestamp: datetime
    total_feedback_24h: int
    analyzed_24h: int
    p0_24h: int
    pending_tasks: int
    failed_dispatch_24h: int
    processing_latency_p95_sec: float
