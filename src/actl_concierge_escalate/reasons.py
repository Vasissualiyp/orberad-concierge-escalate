"""The signs that a turn of the concierge failed, read from what ``concierge.threads`` gives."""

from __future__ import annotations

import re
from typing import Any

REASONS = ("failed", "offline", "tool_error", "says_cannot", "no_answer")

CANNOT_RE = re.compile(
    r"\bI\s+(?:can(?:no|['’])t|cannot|am\s+(?:not\s+able|unable)"
    r"|(?:do\s+not|don['’]t)\s+have\s+(?:a\s+|any\s+|the\s+)?(?:tool|way|access))"
    r"|\b(?:no|not\s+a)\s+(?:tool|way)\s+(?:to|for)\b"
    r"|\b(?:is|are)\s+not\s+(?:available|supported)\b"
    r"|\b(?:isn['’]t|aren['’]t)\s+(?:available|supported)\b"
    r"|\boutside\s+what\s+I\s+can\b",
    re.I,
)

_CHATTER = re.compile(
    r"highlight|\bchip|\blink|button|placeholder|\bstray\b|\bignore\b|in the app", re.I
)

ERROR_TEXT = {
    "timeout": "the concierge did not answer in time",
    "budget": "the model reached its budget for one question",
    "too_many_tools": "the model made too many tool calls",
    "rate_limited": "the model engine is rate limited",
    "interrupted": "the question was interrupted",
    "engine_failed": "the model engine failed",
}


def has_substance(answer: str) -> bool:
    """True when the answer has a sentence of more than ~40 chars that is not highlight or link
    talk (tokens removed)."""
    text = re.sub(
        r"\[\[[^\]]*\]\]|@agent:[0-9a-f]{4,12}|@group:(\"[^\"]+\"|\S+)", "", str(answer or "")
    )
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if len(sentence.strip()) > 40 and not _CHATTER.search(sentence):
            return True
    return False


def reasons(turn: dict[str, Any], models_on: bool = True) -> list[str]:
    """Failure codes of one finished turn, in REASONS order. An ``offline`` answer counts only
    when model use is on: without it every answer is one."""
    if turn.get("state") == "running" or turn.get("engine") == "agent":
        return []
    out = []
    answer = turn.get("answer") or ""
    if turn.get("state") == "failed" or turn.get("error") not in (None, "stopped"):
        out.append("failed")
    if models_on and turn.get("engine") == "offline":
        out.append("offline")
    if any(row.get("ok") is False for row in turn.get("tools") or []):
        out.append("tool_error")
    if CANNOT_RE.search(str(answer)[:4000]):
        out.append("says_cannot")
    if turn.get("state") == "done" and not has_substance(answer):
        out.append("no_answer")
    return out


def reason_lines(turn: dict[str, Any], models_on: bool = True) -> list[str]:
    """Human text per reason."""
    out = []
    for code in reasons(turn, models_on):
        if code == "failed":
            why = ERROR_TEXT.get(turn.get("error") or "", ERROR_TEXT["engine_failed"])
            out.append("The turn failed: " + why)
        elif code == "offline":
            out.append("Answered offline from the records (no model)")
        elif code == "tool_error":
            names = [str(r.get("name") or "?") for r in turn["tools"] if r.get("ok") is False]
            out.append("A tool failed: " + ", ".join(names[:5]))
        elif code == "says_cannot":
            out.append("The concierge said it cannot do it")
        else:
            out.append("No real answer")
    return out
