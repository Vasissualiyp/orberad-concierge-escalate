"""Concierge escalate: hand what the concierge could not do to a coding agent, after a person's
confirm.

This module only declares. What a route or a command does is imported when it is first used, and
nothing is read, written or started at boot.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

__version__ = "0.1.0"

PREVIEWS_PER_MINUTE = 60  # a note asks again at every pause in the typing
CONFIRMS_PER_MINUTE = 2


class _Contributor:
    id = "concierge-escalate"
    owner = "concierge-escalate"
    requires = ("concierge",)

    def register(self, api: Any) -> None:
        from agentctl_core.kernel.contrib import (
            AssetBundle,
            CliCommand,
            RateCategory,
            Route,
            SseEvent,
        )
        from agentctl_core.kernel.lazy import lazy

        from . import app, conf, routes

        for schema in conf.schemas():
            api.points.contribute("core.settings", schema)
        for method, path, target, policy in routes.ROUTES:
            api.points.contribute("core.routes", Route(method, path, lazy(target), policy))
        command = CliCommand(
            "concierge-escalate",
            "show what would be sent to a coding agent",
            f"{__name__}.cli:Command",
        )
        api.points.contribute("core.cli", command)
        for name, per_minute in (
            ("concierge-escalate", PREVIEWS_PER_MINUTE),
            ("concierge-escalate-confirm", CONFIRMS_PER_MINUTE),
        ):
            api.points.contribute("core.rate_limits", RateCategory(name, per_minute))
        event = SseEvent(app.EVENT, "all", lambda e: {"id": e.data.get("id")}, "owner")
        api.points.contribute("core.sse_events", event)
        bundle = AssetBundle(
            "concierge-escalate",
            str(Path(__file__).resolve().parent / "static"),
            entries=("index.js",),
            css=("ccesc.css",),
        )
        api.points.contribute("core.assets", bundle)
        api.on_ready(lambda booted: app.set_app(app.App(api=api, booted=booted)))


contributor = _Contributor()
"""Hand what the concierge could not do to a coding agent, after a confirm."""
