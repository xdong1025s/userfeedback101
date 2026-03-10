from __future__ import annotations

from fastapi import FastAPI, Header, HTTPException, Request

from .config import Config
from .connectors.gmail_connector import GmailConnector
from .connectors.reddit_connector import RedditConnector
from .models import CardActionRequest, Channel, TaskStatus
from .orchestrator import FeedbackOrchestrator
from .pipeline import FeedbackAnalyzer
from .services.approval import ApprovalService
from .services.channel_reply import ChannelReplyClient
from .services.dispatch import DispatchService
from .services.lark_base import LarkBaseSyncService
from .services.lark_card import LarkCardService
from .services.lark_client import LarkAPIClient
from .services.lark_doc import LarkDocCardPusher, LarkDocService
from .services.llm import LLMService
from .services.preprocess import FeedbackPreprocessor
from .services.reporting import DailyReportService
from .storage import SQLiteStore

app = FastAPI(title="User Feedback Assistant Agent", version="0.2.0")

config = Config()
store = SQLiteStore()
lark_client = LarkAPIClient(config)
llm_service = LLMService(config)
analyzer = FeedbackAnalyzer(config, llm_service)
preprocessor = FeedbackPreprocessor()
report_service = DailyReportService(config)
card_service = LarkCardService(config, lark_client)
channel_client = ChannelReplyClient(config)
approval_service = ApprovalService(store, analyzer, config, card_service)
dispatch_service = DispatchService(store, channel_client)
lark_base_service = LarkBaseSyncService(config, lark_client)
lark_doc_service = LarkDocService(config, lark_client)
lark_doc_pusher = LarkDocCardPusher(config, lark_client)

reddit_connector = RedditConnector(config)
gmail_connector = GmailConnector(config)

orchestrator = FeedbackOrchestrator(
    config=config,
    store=store,
    analyzer=analyzer,
    preprocessor=preprocessor,
    report_service=report_service,
    approval_service=approval_service,
    dispatch_service=dispatch_service,
    lark_base_service=lark_base_service,
    lark_doc_service=lark_doc_service,
    lark_doc_pusher=lark_doc_pusher,
)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": "0.2.0",
        "timezone": config.timezone,
    }


@app.post("/connectors/reddit/sync")
def sync_reddit() -> dict:
    result = orchestrator.sync_connector(Channel.reddit, reddit_connector)
    return result.model_dump(mode="json")


@app.post("/connectors/gmail/sync")
def sync_gmail() -> dict:
    result = orchestrator.sync_connector(Channel.gmail, gmail_connector)
    return result.model_dump(mode="json")


@app.post("/analysis/run")
def run_analysis(window: int = 120) -> dict:
    result = orchestrator.run_analysis(window_minutes=window)
    return result.model_dump(mode="json")


@app.post("/lark/base/sync")
def sync_lark_base(limit: int = 100) -> dict:
    return orchestrator.sync_lark_base(limit=limit)


@app.post("/lark/webhook/card-action")
async def lark_card_action(
    request: Request,
    x_lark_timestamp: str | None = Header(default=None),
    x_lark_signature: str | None = Header(default=None),
) -> dict:
    body = await request.body()

    if not card_service.verify_signature(body, x_lark_timestamp or "", x_lark_signature or ""):
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        payload = CardActionRequest.model_validate_json(body)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid payload: {exc}") from exc

    return orchestrator.handle_card_action(payload)


@app.post("/dispatch/send/{task_id}")
def dispatch_send(task_id: str) -> dict:
    result = orchestrator.dispatch_send(task_id)
    if result.get("status") == "not_found":
        raise HTTPException(status_code=404, detail="Task not found")
    return result


@app.get("/reports/daily/{report_date}")
def get_daily_report(report_date: str) -> dict:
    report = orchestrator.generate_daily_report(report_date=report_date)
    return report.model_dump(mode="json")


@app.get("/metrics/ops")
def metrics_ops() -> dict:
    metrics = orchestrator.get_metrics()
    return metrics.model_dump(mode="json")


@app.get("/tasks")
def list_tasks(status: TaskStatus | None = None) -> list[dict]:
    tasks = store.list_tasks(status)
    return [task.model_dump(mode="json") for task in tasks]
