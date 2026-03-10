from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


HTML_TAG_RE = re.compile(r"<[^>]+>")
MULTI_SPACE_RE = re.compile(r"\s+")
EMOJI_RE = re.compile("[\U00010000-\U0010ffff]", flags=re.UNICODE)


@dataclass
class PreprocessResult:
    cleaned_text: str
    language: str
    fingerprint: str


class FeedbackPreprocessor:
    def clean_text(self, text: str) -> str:
        value = HTML_TAG_RE.sub(" ", text or "")
        value = EMOJI_RE.sub(" ", value)
        value = value.replace("\r", "\n")

        lines = [line.strip() for line in value.split("\n") if line.strip()]
        trimmed: list[str] = []
        for line in lines:
            lower = line.lower()
            if lower.startswith("sent from"):
                continue
            if lower in {"--", "best regards", "thanks,"}:
                continue
            trimmed.append(line)

        value = " ".join(trimmed)
        value = MULTI_SPACE_RE.sub(" ", value).strip()
        return value

    def detect_language(self, text: str) -> str:
        if not text:
            return "unknown"
        zh_count = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        ratio = zh_count / max(1, len(text))
        if ratio >= 0.1:
            return "zh"
        return "en"

    def fingerprint(self, channel: str, author: str, text: str) -> str:
        stable = f"{channel}|{author.lower().strip()}|{text.lower().strip()}"
        return hashlib.sha256(stable.encode("utf-8")).hexdigest()

    def process(self, channel: str, author: str, text: str) -> PreprocessResult:
        cleaned = self.clean_text(text)
        language = self.detect_language(cleaned)
        fp = self.fingerprint(channel, author, cleaned)
        return PreprocessResult(cleaned_text=cleaned, language=language, fingerprint=fp)
