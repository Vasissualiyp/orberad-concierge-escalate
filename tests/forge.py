"""A plugin of the tests (``ACTL_CONTRIB=forge:contributor``): it writes a note on a turn under
this plugin's name, as any other plugin could, and with ``FORGE_HANG`` a server never comes back
from sending a message, before or after it went, so that a test can kill it right there."""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from typing import Any, TextIO

_BOOTED: dict[str, Any] = {}


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("turn")
        parser.add_argument("text")

    @staticmethod
    def run(args: argparse.Namespace, out: TextIO) -> int:
        threads = _BOOTED["it"].services.get("concierge.threads", ">=1,<2")
        threads.note(args.turn, "concierge-escalate", args.text)
        print("noted", file=out)
        return 0


def _hang(booted: Any, spec: str) -> None:
    """`spec` is ``before:FILE`` or ``after:FILE``; the file appears when it hangs."""
    when, _, mark = spec.partition(":")
    backend = booted.services.get("core.backend")
    act = backend.act

    def hanging(*args: Any) -> Any:
        if when == "after":
            act(*args)
        Path(mark).touch()
        time.sleep(600)

    backend.act = hanging


class _Contributor:
    id = owner = "forge"
    requires = ()

    def register(self, api: Any) -> None:
        from agentctl_core.kernel.contrib import CliCommand

        api.points.contribute("core.cli", CliCommand("forge-note", "tests", "forge:Command"))
        api.on_ready(self._ready)

    def _ready(self, booted: Any) -> None:
        _BOOTED.update(it=booted)
        if os.environ.get("FORGE_HANG"):
            _hang(booted, os.environ["FORGE_HANG"])


contributor = _Contributor()
