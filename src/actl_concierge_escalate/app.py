"""Everything a handler needs: the contributor's Api and the booted services."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from agentctl_core.kernel import log
from agentctl_core.kernel.errors import ActlError, Refused
from agentctl_core.model.types import Event

OWNER = "concierge-escalate"
EVENT = "concierge-escalate.changed"
_log = log.get(OWNER)


@dataclass
class App:
    api: Any
    booted: Any

    def backend(self) -> Any:
        found = self.booted.services.get("core.backend")
        if found is None:
            raise Refused("unsupported", "agents cannot be reached here")
        return found

    def threads(self) -> Any:
        return self.booted.services.get("concierge.threads", ">=1,<2")

    @cached_property
    def ledger(self) -> Any:
        from .ccstore import Ledger

        return Ledger(self.api)

    def conf(self) -> Any:
        from .conf import Conf

        backend = self.booted.services.get("core.backend")
        return Conf.load(self.api, self.booted.config, backend)

    def note(self, turn_id: str, **value: Any) -> None:
        """A note on the turn, for showing only: nothing reads it back to decide anything."""
        try:
            self.threads().note(turn_id, OWNER, json.dumps(value))
        except ActlError as error:
            _log.info("no note on turn %s: %s", turn_id, error)

    def changed(self, turn_id: str) -> None:
        """Tell open views to ask again."""
        try:
            self.api.journal().append(Event(EVENT, {"id": turn_id}))
        except (OSError, ValueError) as error:
            _log.warning("cannot journal a change: %s", error)


_APP: App | None = None


def set_app(app: App | None) -> None:
    global _APP  # noqa: PLW0603
    _APP = app


def get() -> App:
    if _APP is None:
        raise ActlError("concierge-escalate is not booted")
    return _APP
