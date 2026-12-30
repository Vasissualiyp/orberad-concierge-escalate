"""The plugin's own record of what a person sent: ids, refs, states, counts and hashes, no text.

It alone says what was already sent, how many today and which agents were started for this
plugin. Nothing of it is taken from the fleet, a record's refs or a turn's note.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from agentctl_core.kernel.clock import iso
from agentctl_core.kernel.errors import Refused

KEEP = 500
WAIT_S = 0.2
# a step that was under way when the process went: what is known about it. Whether the message
# itself may have arrived is the entry's own mark ``maybe``, set before it is sent.
_LOST = {"starting": "unclear", "sending": "started"}


def _left(entry: dict[str, Any]) -> dict[str, Any]:
    status = entry["status"]
    if status not in _LOST:
        return entry
    return {**entry, "status": _LOST[status], "error": "interrupted"}


def _try(fd: int, kind: int = fcntl.LOCK_EX) -> bool:
    try:
        fcntl.flock(fd, kind | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


class Ledger:
    def __init__(self, api: Any) -> None:
        self._api = api

    def _store(self) -> Any:
        return self._api.store("entries")

    def _lock_path(self) -> Any:
        return self._store().path.with_name("confirm.lock")

    @contextlib.contextmanager
    def one_at_a_time(self) -> Iterator[None]:
        """Held for a whole confirm; a second one is refused, not queued. It is tried for a moment,
        so that a reader that asks whether it is held is never in a person's way."""
        path = self._lock_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            deadline = time.monotonic() + WAIT_S
            while not _try(fd):
                if time.monotonic() >= deadline:
                    raise Refused("busy", "one escalation at a time")
                time.sleep(0.005)
            self._settle()
            yield
        finally:
            os.close(fd)

    def _settle(self) -> None:
        """Keep what an earlier process left behind. Only the holder of the lock may: nobody else
        is at work, and while it is held nobody could tell a lost step from one under way."""

        def change(data: dict) -> dict:
            data["entries"] = [_left(e) for e in data.get("entries", [])]
            return data

        if any(e["status"] in _LOST for e in self._read()):
            self._store().update(change)

    def _held(self) -> bool:
        try:
            fd = os.open(self._lock_path(), os.O_RDWR)
        except OSError:
            return False
        try:
            return not _try(fd, fcntl.LOCK_SH)  # shared: two readers are not in each other's way
        finally:
            os.close(fd)  # also frees the lock this took

    def _read(self) -> list[dict[str, Any]]:
        return self._store().read().get("entries", [])

    def entries(self) -> list[dict[str, Any]]:
        """Oldest first. A step nobody is doing any more is shown as what it left behind."""
        found = self._read()
        if any(e["status"] in _LOST for e in found) and not self._held():
            found = [_left(e) for e in self._read()]  # again: it may have ended just now
        return found

    def add(self, entry: dict[str, Any]) -> None:
        def change(data: dict) -> dict:
            data["entries"] = [*data.get("entries", []), entry][-KEEP:]
            return data

        self._store().update(change)

    def patch(self, eid: str, **patch: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}

        def change(data: dict) -> dict:
            for entry in data.get("entries", []):
                if entry["id"] == eid:
                    entry.update(patch)
                    out.update(entry)
            return data

        self._store().update(change)
        return out

    def for_turn(self, turn_id: str) -> dict[str, Any] | None:
        """The entry that counts for a turn: the newest one that is not a clean failure."""
        for entry in reversed(self.entries()):
            if entry["turn"] == turn_id and entry["status"] != "failed":
                return entry
        return None

    def used(self, eid: str) -> bool:
        return any(e["id"] == eid for e in self.entries())

    def today(self, cap: int) -> dict[str, int]:
        day = iso(self._api.clock.now())[:10]
        n = sum(1 for e in self.entries() if e["at"][:10] == day and e["status"] != "failed")
        return {"n": n, "cap": cap}

    def seconds_left_today(self) -> int:
        now = self._api.clock.now()
        at = datetime.fromtimestamp(now, UTC)
        return max(1, 86400 - (at.hour * 3600 + at.minute * 60 + at.second))

    def started(self) -> list[dict[str, Any]]:
        """Entries whose agent this plugin started, newest first."""
        return [e for e in reversed(self.entries()) if e["mode"] == "new" and e.get("ref")]
