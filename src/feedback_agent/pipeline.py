from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from .config import Config
from .models import AnalysisResult, FeedbackItem, Sentiment, Severity
from .services.llm import LLMService


NEGATIVE_WORDS = {
    "bug",
    "crash",
    "freeze",
    "lag",
    "drain",
    "overheat",
    "bad",
    "terrible",
    "broken",
    "卡",
    "闪退",
    "发热",
    "耗电",
    "掉电",
    "糟糕",
    "无法",
}

POSITIVE_WORDS = {
    "great",
    "awesome",
    "love",
    "smooth",
    "thanks",
    "excellent",
    "good",
    "喜欢",
    "流畅",
    "好用",
    "感谢",
    "优秀",
}

CRITICAL_WORDS = {
    "cannot boot",
    "data loss",
    "security",
    "payment failed",
    "unable to use",
    "无法开机",
    "数据丢失",
    "无法使用",
}

HIGH_WORDS = {
    "crash",
    "stuck",
    "overheat",
    "battery drain",
    "闪退",
    "卡死",
    "严重",
    "黑屏",
}

FEATURE_WORDS = {
    "feature request",
    "please add",
    "建议",
    "希望",
    "能否",
    "would be great if",
}


class FeedbackAnalyzer:
    def __init__(self, config: Config, llm_service: LLMService) -> None:
        self.config = config
        self.llm_service = llm_service

    def analyze(self, feedback: FeedbackItem) -> AnalysisResult:
        text = (feedback.cleaned_content or feedback.content).strip()
        lowered = text.lower()

        module, module_conf = self._classify_module(lowered)
        sentiment, sentiment_conf = self._classify_sentiment(lowered)
        severity, severity_conf = self._classify_severity(lowered)
        summary = self._summarize(text)
        tags = self._extract_tags(lowered, module, sentiment, severity)

        rule_hit, rule_reason, rule_score = self._p0_rule_score(lowered)
        llm_review = self.llm_service.review_p0(text, rule_reason)
        p0_score = max(rule_score, llm_review.score)
        is_p0 = bool(rule_hit or p0_score >= self.config.p0_threshold)

        language_detected = feedback.language if feedback.language != "auto" else self._detect_language(text)
        reply = self.llm_service.draft_reply(
            text=text,
            module=module,
            severity=severity.value,
            language=language_detected,
        )

        confidence = round((module_conf + sentiment_conf + severity_conf) / 3, 2)
        cluster_id = self._cluster_id(module, text)

        return AnalysisResult(
            feedback_id=feedback.id,
            module=module,
            module_confidence=module_conf,
            sentiment=sentiment,
            sentiment_confidence=sentiment_conf,
            severity=severity,
            summary=summary,
            reply_draft=reply,
            tags=tags,
            confidence=confidence,
            p0_score=round(p0_score, 2),
            is_p0=is_p0,
            cluster_id=cluster_id,
            language_detected=language_detected,
            analyzed_at=datetime.now(UTC),
        )

    def should_create_task(self, analysis: AnalysisResult, original_text: str) -> tuple[bool, str, int]:
        lowered = original_text.lower()

        if analysis.is_p0:
            return True, "P0 issue requires immediate triage and owner response.", 3

        if analysis.severity == Severity.high:
            return True, "High severity issue should be acknowledged quickly.", 3

        if any(phrase in lowered for phrase in FEATURE_WORDS):
            return True, "Detailed feature request worth direct engagement.", 2

        if analysis.sentiment == Sentiment.positive and len(original_text) >= 80:
            return True, "High-quality positive feedback can be amplified.", 1

        return False, "No action task required.", 0

    def _classify_module(self, lowered: str) -> tuple[str, float]:
        best_module = "general"
        best_score = 0

        for module, keywords in self.config.module_keywords.items():
            score = sum(1 for keyword in keywords if keyword.lower() in lowered)
            if score > best_score:
                best_score = score
                best_module = module

        if best_score == 0:
            return best_module, 0.45

        conf = min(0.95, 0.55 + best_score * 0.1)
        return best_module, conf

    def _classify_sentiment(self, lowered: str) -> tuple[Sentiment, float]:
        pos = sum(1 for w in POSITIVE_WORDS if w in lowered)
        neg = sum(1 for w in NEGATIVE_WORDS if w in lowered)

        if pos > neg:
            return Sentiment.positive, min(0.95, 0.55 + pos * 0.1)
        if neg > pos:
            return Sentiment.negative, min(0.95, 0.55 + neg * 0.1)
        return Sentiment.neutral, 0.5

    def _classify_severity(self, lowered: str) -> tuple[Severity, float]:
        if any(word in lowered for word in CRITICAL_WORDS):
            return Severity.critical, 0.92
        if any(word in lowered for word in HIGH_WORDS):
            return Severity.high, 0.82
        if any(word in lowered for word in NEGATIVE_WORDS):
            return Severity.medium, 0.7
        return Severity.low, 0.55

    def _p0_rule_score(self, lowered: str) -> tuple[bool, str, float]:
        if any(word in lowered for word in CRITICAL_WORDS):
            return True, "critical rule hit", 0.95

        if "crash" in lowered or "闪退" in lowered:
            return False, "crash pattern hit", 0.78

        return False, "no critical pattern", 0.2

    def _summarize(self, text: str) -> str:
        value = " ".join(text.split())
        if len(value) <= 180:
            return value
        return f"{value[:177]}..."

    def _extract_tags(
        self,
        lowered: str,
        module: str,
        sentiment: Sentiment,
        severity: Severity,
    ) -> list[str]:
        tags = [f"module:{module}", f"sentiment:{sentiment.value}", f"severity:{severity.value}"]
        if any(word in lowered for word in FEATURE_WORDS):
            tags.append("intent:feature_request")
        if "crash" in lowered or "闪退" in lowered:
            tags.append("issue:crash")
        return tags

    def _cluster_id(self, module: str, text: str) -> str:
        key = f"{module}:{text.lower().split(' ')[:8]}"
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return f"{module}-{digest[:10]}"

    def _detect_language(self, text: str) -> str:
        zh_count = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        return "zh" if zh_count / max(1, len(text)) >= 0.1 else "en"
