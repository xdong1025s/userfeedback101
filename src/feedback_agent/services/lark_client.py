from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from ..config import Config


class LarkAPIClient:
    def __init__(self, config: Config) -> None:
        self.config = config
        self._tenant_token: str | None = None
        self._token_expire_at: datetime | None = None

    def has_credentials(self) -> bool:
        return bool(self.config.lark_app_id and self.config.lark_app_secret)

    def request(self, method: str, path: str, json_payload: dict[str, Any] | None = None) -> dict:
        if not self.has_credentials():
            raise RuntimeError("Lark credentials not configured")

        token = self._get_tenant_token()
        url = f"https://open.feishu.cn{path}"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        with httpx.Client(timeout=20) as client:
            resp = client.request(method=method, url=url, headers=headers, json=json_payload)
            resp.raise_for_status()
            payload = resp.json()

        if payload.get("code", 0) != 0:
            raise RuntimeError(f"Lark API error: {payload}")
        return payload

    def _get_tenant_token(self) -> str:
        now = datetime.now(UTC)
        if self._tenant_token and self._token_expire_at and now < self._token_expire_at:
            return self._tenant_token

        with httpx.Client(timeout=20) as client:
            resp = client.post(
                "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                json={
                    "app_id": self.config.lark_app_id,
                    "app_secret": self.config.lark_app_secret,
                },
            )
            resp.raise_for_status()
            payload = resp.json()

        if payload.get("code", 0) != 0:
            raise RuntimeError(f"Failed to get Lark tenant token: {payload}")

        self._tenant_token = payload.get("tenant_access_token")
        expire = int(payload.get("expire", 7200))
        self._token_expire_at = now + timedelta(seconds=max(60, expire - 120))
        if not self._tenant_token:
            raise RuntimeError("Lark tenant token is empty")
        return self._tenant_token
