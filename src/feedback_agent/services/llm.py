from __future__ import annotations

import json
from dataclasses import dataclass

import httpx

from ..config import Config


@dataclass
class P0Review:
    is_p0: bool
    score: float
    reason: str


class LLMService:
    def __init__(self, config: Config) -> None:
        self.config = config

    def review_p0(self, text: str, rule_reason: str) -> P0Review:
        if not self.config.can_use_openai():
            return self._fallback_review(text, rule_reason)

        prompt = (
            "You are a strict triage reviewer."
            " Return JSON only with keys: is_p0(bool), score(float 0-1), reason(str)."
            " P0 means severe outage, crash-unusable, security/data loss, boot failure, payment block."
            f" Rule signal: {rule_reason}."
            f" Feedback: {text}"
        )

        try:
            with httpx.Client(timeout=30) as client:
                resp = client.post(
                    "https://api.openai.com/v1/responses",
                    headers={
                        "Authorization": f"Bearer {self.config.openai_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.config.openai_model,
                        "input": prompt,
                        "temperature": 0.0,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
                text_output = payload.get("output_text", "")
                parsed = json.loads(text_output)
                return P0Review(
                    is_p0=bool(parsed.get("is_p0", False)),
                    score=float(parsed.get("score", 0.0)),
                    reason=str(parsed.get("reason", "LLM review")),
                )
        except Exception:
            return self._fallback_review(text, rule_reason)

    def draft_reply(
        self,
        text: str,
        module: str,
        severity: str,
        language: str,
    ) -> str:
        if not self.config.can_use_openai():
            return self._fallback_reply(module, severity, language)

        prompt = (
            "Write a user-facing response in Nothing style: geeky, concise, sincere."
            " Avoid over-promising. Ask for next diagnostic details (device model, OS version, repro steps)."
            " Keep under 90 words."
            f" Module: {module}; Severity: {severity}; Language: {language}."
            f" Feedback: {text}"
        )

        try:
            with httpx.Client(timeout=30) as client:
                resp = client.post(
                    "https://api.openai.com/v1/responses",
                    headers={
                        "Authorization": f"Bearer {self.config.openai_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.config.openai_model,
                        "input": prompt,
                        "temperature": 0.2,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
                text_output = payload.get("output_text", "").strip()
                if text_output:
                    return text_output
        except Exception:
            pass

        return self._fallback_reply(module, severity, language)

    def _fallback_review(self, text: str, rule_reason: str) -> P0Review:
        lowered = text.lower()
        critical_words = ["cannot boot", "无法开机", "data loss", "security", "payment failed", "无法使用"]
        hit = any(w in lowered for w in critical_words)
        score = 0.9 if hit else (0.82 if "crash" in lowered or "闪退" in lowered else 0.35)
        return P0Review(is_p0=score >= self.config.p0_threshold, score=score, reason=rule_reason)

    def _fallback_reply(self, module: str, severity: str, language: str) -> str:
        if language == "zh":
            return (
                "感谢你的详细反馈。我们已将问题同步给相关负责人并开始排查。"
                "请补充设备型号、系统版本和复现步骤，便于我们更快定位。"
            )
        return (
            "Thanks for the detailed report. We have routed this to the owner and started investigation. "
            "Please share your device model, OS version, and repro steps so we can diagnose faster."
        )
