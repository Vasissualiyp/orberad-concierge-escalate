"""The settings of ``[plugins.concierge-escalate]``.

``repos`` says where the files of a conversation go and where an agent is started, so it is read
from the config files only (``x-file-only``). ``per_day`` and ``choices`` are harmless and may be
changed on the web.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agentctl_core.kernel import log
from agentctl_core.kernel.contrib import SettingsSchema
from agentctl_core.model import ids

_log = log.get("concierge-escalate")

PER_DAY = 5
PATH_MAX = 400
MODEL_RE = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,79})?")  # never an option
KIND_RE = re.compile(r"[a-z][a-z0-9-]{0,23}")
CHOICES_MAX = 12
REPOS_MAX = 8

_TEXT = {"type": "string", "default": ""}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "repos": {
            "type": "array",
            "default": [],
            "x-file-only": True,
            "items": {"type": "object", "properties": {"host": _TEXT, "path": _TEXT}},
        },
        "per_day": {"type": "integer", "default": PER_DAY, "minimum": 0, "maximum": 50},
        "choices": {
            "type": "array",
            "default": [],
            "items": {
                "type": "object",
                "properties": {"kind": _TEXT, "model": _TEXT, "label": _TEXT},
            },
        },
    },
}


def schemas() -> list[SettingsSchema]:
    return [SettingsSchema("concierge-escalate", "server", SCHEMA)]


@dataclass(frozen=True)
class Repo:
    """One configured checkout; ``id`` is its place in the list, which the browser names."""

    id: int
    host: str  # "" is this machine
    path: str


@dataclass(frozen=True)
class Choice:
    id: int
    kind: str
    model: str
    label: str


def _repo(number: int, raw: Any) -> Repo | None:
    if not isinstance(raw, Mapping):
        return None
    host, path = raw.get("host", ""), raw.get("path")
    if not isinstance(host, str) or (host and not ids.valid_host(host)):
        return None
    ok = isinstance(path, str) and path.isprintable() and 0 < len(path) <= PATH_MAX
    if not ok or not (path.startswith("/") or path.startswith("~/")):
        return None
    return Repo(number, host, path.rstrip("/") or "/")


def _choice(number: int, raw: Any) -> Choice | None:
    if not isinstance(raw, Mapping):
        return None
    kind, model, label = (raw.get(k, "") for k in ("kind", "model", "label"))
    if not all(isinstance(v, str) for v in (kind, model, label)):
        return None
    if not KIND_RE.fullmatch(kind) or not MODEL_RE.fullmatch(model):
        return None
    label = " ".join(label.split())[:40] or model or kind
    return Choice(number, kind, model, label) if label.isprintable() else None


def _parsed(raw: Any, parse: Any, limit: int, name: str) -> tuple[Any, ...]:
    if not isinstance(raw, (list, tuple)):
        if raw is not None:
            _log.warning("plugins.concierge-escalate.%s is not a list", name)
        return ()
    found = []
    for number, item in enumerate(raw[:limit]):
        parsed = parse(number, item)
        if parsed is None:
            _log.warning("plugins.concierge-escalate.%s entry %d is not usable", name, number)
        else:
            found.append(parsed)
    return tuple(found)


@dataclass(frozen=True)
class Conf:
    repos: tuple[Repo, ...] = ()
    per_day: int = PER_DAY
    choices: tuple[Choice, ...] = ()
    models_on: bool = False  # the concierge's: without it every answer is an offline one

    @classmethod
    def load(cls, api: Any, config: Any, backend: Any | None = None) -> Conf:
        saved = _saved(backend)

        def read(name: str) -> Any:
            return saved[name] if name in saved else api.settings.get(name, None)

        per_day = read("per_day")
        if isinstance(per_day, bool) or not isinstance(per_day, int) or not 0 <= per_day <= 50:
            per_day = PER_DAY
        return cls(
            # from the config files only: a value saved from a page changes nothing
            repos=_parsed(
                config.get("plugins.concierge-escalate.repos", None), _repo, REPOS_MAX, "repos"
            ),
            per_day=per_day,
            choices=_parsed(read("choices"), _choice, CHOICES_MAX, "choices"),
            models_on=config.get("plugins.concierge.models_on", None) is True,
        )


def _saved(backend: Any | None) -> Mapping[str, Any]:
    if backend is None:
        return {}
    try:
        return backend.settings()["values"].get("concierge-escalate", {})
    except Exception as error:
        _log.debug("no saved settings: %s", error)
        return {}
