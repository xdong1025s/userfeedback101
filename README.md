# User Feedback Assistant Agent (Phase 2)

## 1. 需求是什么
目标：把用户反馈处理从“多平台手工搬运”升级为“自动采集 + 智能分析 + Lark 协同 + 审批外发闭环”。

本阶段覆盖：
1. Reddit/Gmail 自动采集（游标增量）。
2. 预处理（清洗/语言检测/去重）+ 规则+LLM 分析（模块、情绪、严重度、P0）。
3. 结构化主库（SQLite）+ Lark Base 同步视图。
4. P0 卡片告警、回调审批、审批后跨平台回复。
5. 每日深度日报（趋势/聚类/痛点/原声/@负责人）+ 卡片推送。
6. 运维指标与 cron 脚本。

## 2. 技术是什么
- Python 3.11+
- FastAPI
- SQLite（主库）
- Pydantic
- httpx（外部 API）
- Pytest

### 架构
1. Connector：`pull(since_cursor) -> RawFeedback[], next_cursor`
2. Preprocess：HTML/emoji/签名清洗，语言检测，指纹去重
3. Analyzer：规则 + LLM 双判定，产出 P0 与回复草案
4. Orchestrator：采集、分析、Lark 同步、审批、发送、日报
5. Delivery：Lark Base / Doc / Card + Reddit/Gmail 回复

## 3. 已实现能力
- [x] Reddit/Gmail connector（有凭据走真实 API；无凭据走本地 mock）
- [x] 游标表 `ingestion_cursors`
- [x] 去重表 `dedupe_fingerprints`
- [x] 分析增强字段：`module_confidence/sentiment_confidence/p0_score/is_p0/cluster_id/language_detected`
- [x] 任务增强字段：`trigger_reason/target_channel/target_owner_id/card_message_id/approval_deadline/send_attempts`
- [x] Lark Base 同步状态表 `lark_sync_state`
- [x] 发送重试记录表 `delivery_attempts`
- [x] 回调幂等表 `callback_idempotency`
- [x] 深度日报生成 + Doc/Card 推送（本地无凭据自动 fallback）
- [x] 指标接口 `/metrics/ops`

## 4. API
- `POST /connectors/reddit/sync`
- `POST /connectors/gmail/sync`
- `POST /analysis/run?window=120`
- `POST /lark/base/sync?limit=100`
- `POST /lark/webhook/card-action`
- `POST /dispatch/send/{task_id}`
- `GET /reports/daily/{date}`
- `GET /metrics/ops`
- `GET /tasks`
- `GET /health`

## 5. 数据表
- `feedback_items`
- `analysis_results`
- `approval_tasks`
- `event_logs`
- `ingestion_cursors`
- `dedupe_fingerprints`
- `cluster_results`
- `lark_sync_state`
- `delivery_attempts`
- `callback_idempotency`

## 6. 快速开始
### 6.1 安装
```bash
python3 -m pip install -e ".[dev]"
```

### 6.2 启动 API
```bash
python3 -m uvicorn feedback_agent.main:app --reload --app-dir src
```

### 6.3 运行样例闭环
```bash
python3 scripts/bootstrap_sample.py
```

### 6.4 运行测试
```bash
python3 -m pytest -q
```

## 7. 定时任务
### 推荐 cron（Asia/Shanghai）
```cron
*/2 * * * * cd /path/to/project && python3 scripts/run_cron_jobs.py sync
*/2 * * * * cd /path/to/project && python3 scripts/run_cron_jobs.py analyze --window 120
*/1 * * * * cd /path/to/project && python3 scripts/run_cron_jobs.py lark_sync --limit 200
30 8 * * * cd /path/to/project && python3 scripts/run_cron_jobs.py daily_report
```

## 8. 配置
### 8.1 必需 JSON
- `data/module_keywords.json`
- `data/module_owners.json`
- `data/module_owner_ids.json`

### 8.2 环境变量
- OpenAI: `OPENAI_API_KEY`, `OPENAI_MODEL`
- Reddit: `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_REFRESH_TOKEN`, `REDDIT_USER_AGENT`, `REDDIT_SUBREDDITS`
- Gmail: `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN`, `GMAIL_USER_ID`, `GMAIL_QUERY`
- Lark: `LARK_APP_ID`, `LARK_APP_SECRET`, `LARK_BASE_APP_TOKEN`, `LARK_BASE_TABLE_ID`, `LARK_DOC_FOLDER_TOKEN`, `LARK_CARD_RECEIVE_ID`, `LARK_CARD_RECEIVE_ID_TYPE`, `LARK_WEBHOOK_SIGNING_SECRET`
- Runtime: `APP_TIMEZONE`, `P0_THRESHOLD`, `SYNC_BATCH_SIZE`

## 9. Lark 回调签名
当前实现校验方式：
- Header: `X-Lark-Timestamp`, `X-Lark-Signature`
- Signature: `hex(hmac_sha256(secret, f"{timestamp}.{raw_body}"))`
- 5 分钟防重放窗口
- 业务幂等键：`task_id + action_id`

## 10. 当前边界
1. Lark Doc 使用最小可用 API 占位；无凭据时写入本地文件并返回 `local://` URL。
2. Lark Base 同步当前按逐条 upsert（已幂等）；可继续优化为 batch。
3. 社区/Playstore connector 尚未接入（按计划在下一阶段）。
