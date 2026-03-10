from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .models import (
    AnalysisResult,
    ApprovalTask,
    Channel,
    FeedbackIn,
    FeedbackItem,
    Sentiment,
    Severity,
    TaskStatus,
    TaskType,
)


class SQLiteStore:
    def __init__(self, db_path: str = "data/feedback_agent.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS feedback_items (
                    id TEXT PRIMARY KEY,
                    channel TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    thread_id TEXT,
                    author TEXT NOT NULL,
                    content TEXT NOT NULL,
                    cleaned_content TEXT,
                    created_at TEXT NOT NULL,
                    fetched_at TEXT,
                    language TEXT NOT NULL,
                    source_channel TEXT,
                    source_item_id TEXT,
                    source_thread_id TEXT,
                    source_link TEXT,
                    raw_payload_json TEXT NOT NULL DEFAULT '{}',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    dedupe_fingerprint TEXT,
                    inserted_at TEXT NOT NULL,
                    UNIQUE(channel, external_id)
                );

                CREATE TABLE IF NOT EXISTS analysis_results (
                    feedback_id TEXT PRIMARY KEY,
                    module TEXT NOT NULL,
                    module_confidence REAL NOT NULL DEFAULT 0,
                    sentiment TEXT NOT NULL,
                    sentiment_confidence REAL NOT NULL DEFAULT 0,
                    severity TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    reply_draft TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    confidence REAL NOT NULL DEFAULT 0,
                    p0_score REAL NOT NULL DEFAULT 0,
                    is_p0 INTEGER NOT NULL DEFAULT 0,
                    cluster_id TEXT,
                    language_detected TEXT NOT NULL DEFAULT 'unknown',
                    analyzed_at TEXT NOT NULL,
                    FOREIGN KEY(feedback_id) REFERENCES feedback_items(id)
                );

                CREATE TABLE IF NOT EXISTS approval_tasks (
                    id TEXT PRIMARY KEY,
                    feedback_id TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    owner TEXT NOT NULL,
                    target_channel TEXT NOT NULL,
                    target_owner_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    priority INTEGER NOT NULL,
                    trigger_reason TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    draft_reply TEXT NOT NULL,
                    card_message_id TEXT,
                    approval_deadline TEXT,
                    send_attempts INTEGER NOT NULL DEFAULT 0,
                    channel_payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(feedback_id) REFERENCES feedback_items(id)
                );

                CREATE TABLE IF NOT EXISTS event_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ingestion_cursors (
                    channel TEXT PRIMARY KEY,
                    cursor TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dedupe_fingerprints (
                    fingerprint TEXT PRIMARY KEY,
                    feedback_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS cluster_results (
                    cluster_id TEXT PRIMARY KEY,
                    cluster_date TEXT NOT NULL,
                    module TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    item_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS lark_sync_state (
                    feedback_id TEXT PRIMARY KEY,
                    base_record_id TEXT,
                    sync_status TEXT NOT NULL,
                    sync_error TEXT,
                    last_synced_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS delivery_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS callback_idempotency (
                    idempotency_key TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL
                );
                """
            )

            self._ensure_column(conn, "feedback_items", "thread_id", "TEXT")
            self._ensure_column(conn, "feedback_items", "cleaned_content", "TEXT")
            self._ensure_column(conn, "feedback_items", "fetched_at", "TEXT")
            self._ensure_column(conn, "feedback_items", "source_channel", "TEXT")
            self._ensure_column(conn, "feedback_items", "source_item_id", "TEXT")
            self._ensure_column(conn, "feedback_items", "source_thread_id", "TEXT")
            self._ensure_column(conn, "feedback_items", "source_link", "TEXT")
            self._ensure_column(conn, "feedback_items", "raw_payload_json", "TEXT DEFAULT '{}' NOT NULL")
            self._ensure_column(conn, "feedback_items", "dedupe_fingerprint", "TEXT")
            self._ensure_column(conn, "feedback_items", "metadata_json", "TEXT DEFAULT '{}' NOT NULL")

            self._ensure_column(conn, "analysis_results", "module_confidence", "REAL DEFAULT 0 NOT NULL")
            self._ensure_column(conn, "analysis_results", "sentiment_confidence", "REAL DEFAULT 0 NOT NULL")
            self._ensure_column(conn, "analysis_results", "p0_score", "REAL DEFAULT 0 NOT NULL")
            self._ensure_column(conn, "analysis_results", "is_p0", "INTEGER DEFAULT 0 NOT NULL")
            self._ensure_column(conn, "analysis_results", "cluster_id", "TEXT")
            self._ensure_column(conn, "analysis_results", "language_detected", "TEXT DEFAULT 'unknown' NOT NULL")

            self._ensure_column(conn, "approval_tasks", "target_channel", "TEXT DEFAULT 'reddit' NOT NULL")
            self._ensure_column(conn, "approval_tasks", "target_owner_id", "TEXT DEFAULT 'ou_default_pm' NOT NULL")
            self._ensure_column(conn, "approval_tasks", "trigger_reason", "TEXT DEFAULT '' NOT NULL")
            self._ensure_column(conn, "approval_tasks", "card_message_id", "TEXT")
            self._ensure_column(conn, "approval_tasks", "approval_deadline", "TEXT")
            self._ensure_column(conn, "approval_tasks", "send_attempts", "INTEGER DEFAULT 0 NOT NULL")
            self._ensure_column(conn, "approval_tasks", "channel_payload_json", "TEXT DEFAULT '{}' NOT NULL")

            cols = self._table_columns(conn, "feedback_items")
            if "link" in cols:
                conn.execute(
                    """
                    UPDATE feedback_items
                    SET source_link = link
                    WHERE source_link IS NULL AND link IS NOT NULL
                    """
                )

            conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created_at ON feedback_items(created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_analysis_is_p0 ON analysis_results(is_p0, analyzed_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_task_status ON approval_tasks(status, priority)")

    def _table_columns(self, conn: sqlite3.Connection, table_name: str) -> set[str]:
        rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        return {row["name"] for row in rows}

    def _ensure_column(self, conn: sqlite3.Connection, table_name: str, column: str, ddl: str) -> None:
        if column in self._table_columns(conn, table_name):
            return
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column} {ddl}")

    def upsert_feedback(self, feedback: FeedbackIn) -> FeedbackItem:
        now = datetime.now(UTC).isoformat()
        fetched_at = (feedback.fetched_at or datetime.now(UTC)).isoformat()

        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, inserted_at FROM feedback_items WHERE channel = ? AND external_id = ?",
                (feedback.channel.value, feedback.external_id),
            ).fetchone()

            payload = (
                feedback.thread_id,
                feedback.author,
                feedback.content,
                feedback.cleaned_content or feedback.content,
                feedback.created_at.isoformat(),
                fetched_at,
                feedback.language,
                feedback.source_channel or feedback.channel.value,
                feedback.source_item_id or feedback.external_id,
                feedback.source_thread_id or feedback.thread_id,
                feedback.source_link,
                json.dumps(feedback.raw_payload, ensure_ascii=False),
                json.dumps(feedback.metadata, ensure_ascii=False),
            )

            if row:
                feedback_id = row["id"]
                inserted_at = row["inserted_at"]
                conn.execute(
                    """
                    UPDATE feedback_items
                    SET thread_id = ?, author = ?, content = ?, cleaned_content = ?,
                        created_at = ?, fetched_at = ?, language = ?, source_channel = ?,
                        source_item_id = ?, source_thread_id = ?, source_link = ?,
                        raw_payload_json = ?, metadata_json = ?
                    WHERE id = ?
                    """,
                    (*payload, feedback_id),
                )
            else:
                feedback_id = str(uuid.uuid4())
                inserted_at = now
                conn.execute(
                    """
                    INSERT INTO feedback_items (
                        id, channel, external_id, thread_id, author, content, cleaned_content,
                        created_at, fetched_at, language, source_channel, source_item_id,
                        source_thread_id, source_link, raw_payload_json, metadata_json,
                        inserted_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        feedback_id,
                        feedback.channel.value,
                        feedback.external_id,
                        *payload,
                        inserted_at,
                    ),
                )

            return FeedbackItem(
                id=feedback_id,
                inserted_at=datetime.fromisoformat(inserted_at),
                dedupe_fingerprint=None,
                **feedback.model_dump(),
            )

    def set_feedback_fingerprint(self, feedback_id: str, fingerprint: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE feedback_items SET dedupe_fingerprint = ? WHERE id = ?",
                (fingerprint, feedback_id),
            )

    def list_feedback(self, date_str: str | None = None) -> list[FeedbackItem]:
        query = "SELECT * FROM feedback_items"
        params: tuple[str, ...] = ()
        if date_str:
            query += " WHERE substr(created_at, 1, 10) = ?"
            params = (date_str,)
        query += " ORDER BY created_at DESC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_feedback(row) for row in rows]

    def list_unanalyzed_feedback(self, window_minutes: int | None = None) -> list[FeedbackItem]:
        query = (
            """
            SELECT f.* FROM feedback_items f
            LEFT JOIN analysis_results a ON f.id = a.feedback_id
            WHERE a.feedback_id IS NULL
            """
        )
        params: list[str] = []
        if window_minutes is not None:
            cutoff = datetime.now(UTC) - timedelta(minutes=window_minutes)
            query += " AND f.created_at >= ?"
            params.append(cutoff.isoformat())
        query += " ORDER BY f.created_at DESC"

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [self._row_to_feedback(row) for row in rows]

    def get_feedback(self, feedback_id: str) -> FeedbackItem | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM feedback_items WHERE id = ?", (feedback_id,)).fetchone()
            return self._row_to_feedback(row) if row else None

    def upsert_analysis(self, analysis: AnalysisResult) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analysis_results (
                    feedback_id, module, module_confidence, sentiment,
                    sentiment_confidence, severity, summary, reply_draft,
                    tags_json, confidence, p0_score, is_p0, cluster_id,
                    language_detected, analyzed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(feedback_id) DO UPDATE SET
                    module = excluded.module,
                    module_confidence = excluded.module_confidence,
                    sentiment = excluded.sentiment,
                    sentiment_confidence = excluded.sentiment_confidence,
                    severity = excluded.severity,
                    summary = excluded.summary,
                    reply_draft = excluded.reply_draft,
                    tags_json = excluded.tags_json,
                    confidence = excluded.confidence,
                    p0_score = excluded.p0_score,
                    is_p0 = excluded.is_p0,
                    cluster_id = excluded.cluster_id,
                    language_detected = excluded.language_detected,
                    analyzed_at = excluded.analyzed_at
                """,
                (
                    analysis.feedback_id,
                    analysis.module,
                    analysis.module_confidence,
                    analysis.sentiment.value,
                    analysis.sentiment_confidence,
                    analysis.severity.value,
                    analysis.summary,
                    analysis.reply_draft,
                    json.dumps(analysis.tags, ensure_ascii=False),
                    analysis.confidence,
                    analysis.p0_score,
                    1 if analysis.is_p0 else 0,
                    analysis.cluster_id,
                    analysis.language_detected,
                    analysis.analyzed_at.isoformat(),
                ),
            )

    def get_analysis(self, feedback_id: str) -> AnalysisResult | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM analysis_results WHERE feedback_id = ?", (feedback_id,)).fetchone()
            return self._row_to_analysis(row) if row else None

    def list_analyzed_feedback(
        self,
        date_str: str | None = None,
        is_p0: bool | None = None,
    ) -> list[tuple[FeedbackItem, AnalysisResult]]:
        query = (
            """
            SELECT
                f.id as f_id, f.channel, f.external_id, f.thread_id, f.author, f.content,
                f.cleaned_content, f.created_at, f.fetched_at, f.language,
                f.source_channel, f.source_item_id, f.source_thread_id, f.source_link,
                f.raw_payload_json, f.metadata_json, f.dedupe_fingerprint, f.inserted_at,
                a.feedback_id, a.module, a.module_confidence, a.sentiment,
                a.sentiment_confidence, a.severity, a.summary, a.reply_draft,
                a.tags_json, a.confidence, a.p0_score, a.is_p0,
                a.cluster_id, a.language_detected, a.analyzed_at
            FROM feedback_items f
            JOIN analysis_results a ON f.id = a.feedback_id
            WHERE 1 = 1
            """
        )
        params: list[str | int] = []

        if date_str:
            query += " AND substr(f.created_at, 1, 10) = ?"
            params.append(date_str)

        if is_p0 is not None:
            query += " AND a.is_p0 = ?"
            params.append(1 if is_p0 else 0)

        query += " ORDER BY f.created_at DESC"

        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [(self._joined_row_to_feedback(r), self._joined_row_to_analysis(r)) for r in rows]

    def list_analyzed_feedback_by_window(self, window_minutes: int) -> list[tuple[FeedbackItem, AnalysisResult]]:
        cutoff = datetime.now(UTC) - timedelta(minutes=window_minutes)
        query = (
            """
            SELECT
                f.id as f_id, f.channel, f.external_id, f.thread_id, f.author, f.content,
                f.cleaned_content, f.created_at, f.fetched_at, f.language,
                f.source_channel, f.source_item_id, f.source_thread_id, f.source_link,
                f.raw_payload_json, f.metadata_json, f.dedupe_fingerprint, f.inserted_at,
                a.feedback_id, a.module, a.module_confidence, a.sentiment,
                a.sentiment_confidence, a.severity, a.summary, a.reply_draft,
                a.tags_json, a.confidence, a.p0_score, a.is_p0,
                a.cluster_id, a.language_detected, a.analyzed_at
            FROM feedback_items f
            JOIN analysis_results a ON f.id = a.feedback_id
            WHERE f.created_at >= ?
            ORDER BY f.created_at DESC
            """
        )
        with self._connect() as conn:
            rows = conn.execute(query, (cutoff.isoformat(),)).fetchall()
            return [(self._joined_row_to_feedback(r), self._joined_row_to_analysis(r)) for r in rows]

    def create_approval_task(
        self,
        feedback_id: str,
        task_type: TaskType,
        owner: str,
        target_channel: Channel,
        target_owner_id: str,
        priority: int,
        trigger_reason: str,
        rationale: str,
        draft_reply: str,
        approval_deadline: datetime | None,
        channel_payload: dict,
    ) -> ApprovalTask:
        now = datetime.now(UTC)
        task_id = str(uuid.uuid4())

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approval_tasks (
                    id, feedback_id, task_type, owner, target_channel, target_owner_id,
                    status, priority, trigger_reason, rationale, draft_reply,
                    card_message_id, approval_deadline, send_attempts,
                    channel_payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    feedback_id,
                    task_type.value,
                    owner,
                    target_channel.value,
                    target_owner_id,
                    TaskStatus.pending.value,
                    priority,
                    trigger_reason,
                    rationale,
                    draft_reply,
                    None,
                    approval_deadline.isoformat() if approval_deadline else None,
                    0,
                    json.dumps(channel_payload, ensure_ascii=False),
                    now.isoformat(),
                    now.isoformat(),
                ),
            )

        task = self.get_task(task_id)
        if not task:
            raise RuntimeError("Failed to create approval task")
        return task

    def list_tasks(self, status: TaskStatus | None = None) -> list[ApprovalTask]:
        query = "SELECT * FROM approval_tasks"
        params: tuple[str, ...] = ()
        if status:
            query += " WHERE status = ?"
            params = (status.value,)
        query += " ORDER BY priority DESC, created_at DESC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_task(row) for row in rows]

    def get_task(self, task_id: str) -> ApprovalTask | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM approval_tasks WHERE id = ?", (task_id,)).fetchone()
            return self._row_to_task(row) if row else None

    def find_task_by_feedback(self, feedback_id: str) -> ApprovalTask | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM approval_tasks WHERE feedback_id = ? ORDER BY created_at DESC LIMIT 1",
                (feedback_id,),
            ).fetchone()
            return self._row_to_task(row) if row else None

    def update_task_status(
        self,
        task_id: str,
        status: TaskStatus,
        updated_reply: str | None = None,
        card_message_id: str | None = None,
    ) -> ApprovalTask | None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM approval_tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return None

            draft_reply = updated_reply if updated_reply else row["draft_reply"]
            card_value = card_message_id if card_message_id is not None else row["card_message_id"]

            conn.execute(
                """
                UPDATE approval_tasks
                SET status = ?, draft_reply = ?, card_message_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (status.value, draft_reply, card_value, now, task_id),
            )

            row = conn.execute("SELECT * FROM approval_tasks WHERE id = ?", (task_id,)).fetchone()
            return self._row_to_task(row)

    def bump_task_send_attempt(self, task_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE approval_tasks
                SET send_attempts = send_attempts + 1, updated_at = ?
                WHERE id = ?
                """,
                (datetime.now(UTC).isoformat(), task_id),
            )

    def get_task_channel_payload(self, task_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT channel_payload_json FROM approval_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if not row:
                return {}
            return json.loads(row["channel_payload_json"] or "{}")

    def list_pending_tasks_without_card(self) -> list[ApprovalTask]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM approval_tasks
                WHERE status = ? AND (card_message_id IS NULL OR card_message_id = '')
                ORDER BY priority DESC, created_at ASC
                """,
                (TaskStatus.pending.value,),
            ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def set_ingestion_cursor(self, channel: str, cursor: str | None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ingestion_cursors(channel, cursor, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(channel) DO UPDATE SET
                    cursor = excluded.cursor,
                    updated_at = excluded.updated_at
                """,
                (channel, cursor, datetime.now(UTC).isoformat()),
            )

    def get_ingestion_cursor(self, channel: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cursor FROM ingestion_cursors WHERE channel = ?",
                (channel,),
            ).fetchone()
            return row["cursor"] if row else None

    def register_dedupe_fingerprint(self, fingerprint: str, feedback_id: str) -> bool:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT feedback_id FROM dedupe_fingerprints WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            if existing:
                return False

            conn.execute(
                "INSERT INTO dedupe_fingerprints(fingerprint, feedback_id, created_at) VALUES (?, ?, ?)",
                (fingerprint, feedback_id, datetime.now(UTC).isoformat()),
            )
            return True

    def has_dedupe_fingerprint(self, fingerprint: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM dedupe_fingerprints WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()
            return bool(row)

    def upsert_cluster_result(self, cluster_id: str, cluster_date: str, module: str, summary: str, item_count: int) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cluster_results(cluster_id, cluster_date, module, summary, item_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cluster_id) DO UPDATE SET
                    cluster_date = excluded.cluster_date,
                    module = excluded.module,
                    summary = excluded.summary,
                    item_count = excluded.item_count,
                    updated_at = excluded.updated_at
                """,
                (cluster_id, cluster_date, module, summary, item_count, now, now),
            )

    def list_cluster_results(self, cluster_date: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cluster_results WHERE cluster_date = ? ORDER BY item_count DESC",
                (cluster_date,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_unsynced_for_lark(self, limit: int = 100) -> list[tuple[FeedbackItem, AnalysisResult]]:
        query = (
            """
            SELECT
                f.id as f_id, f.channel, f.external_id, f.thread_id, f.author, f.content,
                f.cleaned_content, f.created_at, f.fetched_at, f.language,
                f.source_channel, f.source_item_id, f.source_thread_id, f.source_link,
                f.raw_payload_json, f.metadata_json, f.dedupe_fingerprint, f.inserted_at,
                a.feedback_id, a.module, a.module_confidence, a.sentiment,
                a.sentiment_confidence, a.severity, a.summary, a.reply_draft,
                a.tags_json, a.confidence, a.p0_score, a.is_p0,
                a.cluster_id, a.language_detected, a.analyzed_at
            FROM feedback_items f
            JOIN analysis_results a ON f.id = a.feedback_id
            LEFT JOIN lark_sync_state s ON f.id = s.feedback_id
            WHERE s.feedback_id IS NULL OR s.sync_status != 'synced'
            ORDER BY f.created_at ASC
            LIMIT ?
            """
        )
        with self._connect() as conn:
            rows = conn.execute(query, (limit,)).fetchall()
            return [(self._joined_row_to_feedback(r), self._joined_row_to_analysis(r)) for r in rows]

    def mark_lark_synced(
        self,
        feedback_id: str,
        status: str,
        base_record_id: str | None = None,
        sync_error: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lark_sync_state(feedback_id, base_record_id, sync_status, sync_error, last_synced_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(feedback_id) DO UPDATE SET
                    base_record_id = excluded.base_record_id,
                    sync_status = excluded.sync_status,
                    sync_error = excluded.sync_error,
                    last_synced_at = excluded.last_synced_at
                """,
                (
                    feedback_id,
                    base_record_id,
                    status,
                    sync_error,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def create_delivery_attempt(
        self,
        task_id: str,
        attempt_no: int,
        status: str,
        payload: dict,
        error: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO delivery_attempts(task_id, attempt_no, status, payload_json, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    attempt_no,
                    status,
                    json.dumps(payload, ensure_ascii=False),
                    error,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def reserve_callback_idempotency_key(self, key: str) -> bool:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT idempotency_key FROM callback_idempotency WHERE idempotency_key = ?",
                (key,),
            ).fetchone()
            if existing:
                return False
            conn.execute(
                "INSERT INTO callback_idempotency(idempotency_key, created_at) VALUES (?, ?)",
                (key, datetime.now(UTC).isoformat()),
            )
            return True

    def log_event(self, entity_type: str, entity_id: str, event_type: str, payload: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO event_logs(entity_type, entity_id, event_type, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    entity_type,
                    entity_id,
                    event_type,
                    json.dumps(payload, ensure_ascii=False),
                    datetime.now(UTC).isoformat(),
                ),
            )

    def get_ops_metrics(self) -> dict:
        now = datetime.now(UTC)
        cutoff = (now - timedelta(hours=24)).isoformat()

        with self._connect() as conn:
            total_feedback = conn.execute(
                "SELECT COUNT(1) as c FROM feedback_items WHERE created_at >= ?", (cutoff,)
            ).fetchone()["c"]
            analyzed = conn.execute(
                "SELECT COUNT(1) as c FROM analysis_results WHERE analyzed_at >= ?", (cutoff,)
            ).fetchone()["c"]
            p0_count = conn.execute(
                "SELECT COUNT(1) as c FROM analysis_results WHERE analyzed_at >= ? AND is_p0 = 1",
                (cutoff,),
            ).fetchone()["c"]
            pending_tasks = conn.execute(
                "SELECT COUNT(1) as c FROM approval_tasks WHERE status = ?",
                (TaskStatus.pending.value,),
            ).fetchone()["c"]
            failed_dispatch = conn.execute(
                "SELECT COUNT(1) as c FROM delivery_attempts WHERE created_at >= ? AND status = 'failed'",
                (cutoff,),
            ).fetchone()["c"]
            lat_rows = conn.execute(
                """
                SELECT
                    CAST((julianday(a.analyzed_at) - julianday(f.created_at)) * 86400.0 AS REAL) AS latency
                FROM analysis_results a
                JOIN feedback_items f ON f.id = a.feedback_id
                WHERE a.analyzed_at >= ?
                ORDER BY latency ASC
                """,
                (cutoff,),
            ).fetchall()

        p95 = 0.0
        if lat_rows:
            vals = [max(0.0, row["latency"]) for row in lat_rows]
            idx = int(0.95 * (len(vals) - 1))
            p95 = round(vals[idx], 2)

        return {
            "total_feedback_24h": int(total_feedback),
            "analyzed_24h": int(analyzed),
            "p0_24h": int(p0_count),
            "pending_tasks": int(pending_tasks),
            "failed_dispatch_24h": int(failed_dispatch),
            "processing_latency_p95_sec": p95,
        }

    def _row_to_feedback(self, row: sqlite3.Row) -> FeedbackItem:
        return FeedbackItem(
            id=row["id"],
            channel=row["channel"],
            external_id=row["external_id"],
            thread_id=row["thread_id"],
            author=row["author"],
            content=row["content"],
            cleaned_content=row["cleaned_content"],
            created_at=datetime.fromisoformat(row["created_at"]),
            fetched_at=datetime.fromisoformat(row["fetched_at"]) if row["fetched_at"] else None,
            language=row["language"],
            source_channel=row["source_channel"],
            source_item_id=row["source_item_id"],
            source_thread_id=row["source_thread_id"],
            source_link=row["source_link"],
            raw_payload=json.loads(row["raw_payload_json"] or "{}"),
            metadata=json.loads(row["metadata_json"] or "{}"),
            dedupe_fingerprint=row["dedupe_fingerprint"],
            inserted_at=datetime.fromisoformat(row["inserted_at"]),
        )

    def _row_to_analysis(self, row: sqlite3.Row) -> AnalysisResult:
        return AnalysisResult(
            feedback_id=row["feedback_id"],
            module=row["module"],
            module_confidence=row["module_confidence"],
            sentiment=Sentiment(row["sentiment"]),
            sentiment_confidence=row["sentiment_confidence"],
            severity=Severity(row["severity"]),
            summary=row["summary"],
            reply_draft=row["reply_draft"],
            tags=json.loads(row["tags_json"] or "[]"),
            confidence=row["confidence"],
            p0_score=row["p0_score"],
            is_p0=bool(row["is_p0"]),
            cluster_id=row["cluster_id"],
            language_detected=row["language_detected"],
            analyzed_at=datetime.fromisoformat(row["analyzed_at"]),
        )

    def _joined_row_to_feedback(self, row: sqlite3.Row) -> FeedbackItem:
        return FeedbackItem(
            id=row["f_id"],
            channel=row["channel"],
            external_id=row["external_id"],
            thread_id=row["thread_id"],
            author=row["author"],
            content=row["content"],
            cleaned_content=row["cleaned_content"],
            created_at=datetime.fromisoformat(row["created_at"]),
            fetched_at=datetime.fromisoformat(row["fetched_at"]) if row["fetched_at"] else None,
            language=row["language"],
            source_channel=row["source_channel"],
            source_item_id=row["source_item_id"],
            source_thread_id=row["source_thread_id"],
            source_link=row["source_link"],
            raw_payload=json.loads(row["raw_payload_json"] or "{}"),
            metadata=json.loads(row["metadata_json"] or "{}"),
            dedupe_fingerprint=row["dedupe_fingerprint"],
            inserted_at=datetime.fromisoformat(row["inserted_at"]),
        )

    def _joined_row_to_analysis(self, row: sqlite3.Row) -> AnalysisResult:
        return AnalysisResult(
            feedback_id=row["feedback_id"],
            module=row["module"],
            module_confidence=row["module_confidence"],
            sentiment=Sentiment(row["sentiment"]),
            sentiment_confidence=row["sentiment_confidence"],
            severity=Severity(row["severity"]),
            summary=row["summary"],
            reply_draft=row["reply_draft"],
            tags=json.loads(row["tags_json"] or "[]"),
            confidence=row["confidence"],
            p0_score=row["p0_score"],
            is_p0=bool(row["is_p0"]),
            cluster_id=row["cluster_id"],
            language_detected=row["language_detected"],
            analyzed_at=datetime.fromisoformat(row["analyzed_at"]),
        )

    def _row_to_task(self, row: sqlite3.Row) -> ApprovalTask:
        target_channel = row["target_channel"] if row["target_channel"] else Channel.reddit.value
        task_type = row["task_type"] if row["task_type"] else TaskType.engagement_response.value

        return ApprovalTask(
            id=row["id"],
            feedback_id=row["feedback_id"],
            task_type=TaskType(task_type),
            owner=row["owner"],
            target_channel=Channel(target_channel),
            target_owner_id=row["target_owner_id"] or "ou_default_pm",
            status=TaskStatus(row["status"]),
            priority=row["priority"],
            trigger_reason=row["trigger_reason"] or "",
            rationale=row["rationale"],
            draft_reply=row["draft_reply"],
            card_message_id=row["card_message_id"],
            approval_deadline=datetime.fromisoformat(row["approval_deadline"]) if row["approval_deadline"] else None,
            send_attempts=row["send_attempts"] or 0,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
