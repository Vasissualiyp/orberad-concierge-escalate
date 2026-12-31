"""Stand-ins for the concierge's threads and the base's backend, and a handle made of them. The
plugin's store is the base's real one, in a temporary directory."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from orberad.kernel.errors import NotFound, Refused
from orberad.kernel.store import JsonStore
from orberad.model.types import Actor

from orberad_concierge_escalate import app

NOW = 1_900_000_000.0  # 2030-03-17T17:46:40Z
GOOD = "The date picker in demo-project has two open tasks and nobody is working on either."

PERSON = Actor("web", human=True, via="click", device="d" * 32)


def make_turn(seq: int = 1, **kw: Any) -> dict[str, Any]:
    turn = {
        "id": f"ct-{seq:010x}",
        "seq": seq,
        "at": "2030-03-17T17:00:00Z",
        "q": f"question number {seq} about demo-project",
        "answer": GOOD,
        "state": "done",
        "engine": "claude",
        "tools": [],
        "error": None,
        "notes": {},
    }
    turn.update(kw)
    return turn


class Threads:
    def __init__(self) -> None:
        self.rows: list[dict] = []
        self.notes: list[tuple[str, str, str]] = []
        self.agent_runs = False  # the concierge goes on as a real agent

    def promoted(self) -> bool:
        return self.agent_runs

    def add(self, **kw: Any) -> dict:
        turn = make_turn(len(self.rows) + 1, **kw)
        self.rows.append(turn)
        return turn

    def turns(self, thread: str | None = None, upto: str | None = None, n: int = 6) -> list:
        rows = [t for t in self.rows if t["state"] != "running"]
        if upto is not None:
            at = next((i for i, t in enumerate(rows) if t["id"] == upto), None)
            if at is None:
                raise NotFound("no such turn")
            rows = rows[: at + 1]
        return [dict(t) for t in rows[-n:]]

    def note(self, turn_id: str, owner: str, text: str) -> None:
        self.notes.append((turn_id, owner, text))


def card(key: str, cwd: str, **kw: Any) -> SimpleNamespace:
    values = {
        "ref": f"box1/{key}",
        "sid": key[-6:],
        "host": "box1",
        "cwd": cwd,
        "kind": "claude",
        "model": "",
        "state": "idle",
        "state_since": "2030-03-17T17:30:00+00:00",
        "last_event_at": "2030-03-17T17:30:00+00:00",
        "title": "fix the date picker",
        "question": None,
        "host_stale": False,
        "sub": False,
        "started_by": "",
    }
    values.update(kw)
    return SimpleNamespace(**values)


@dataclass
class Backend:
    cards: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    fail: dict = field(default_factory=dict)  # step -> exception
    hosts_rows: list = field(default_factory=list)
    uploaded: dict = field(default_factory=dict)
    ready: bool = True
    saved: dict = field(default_factory=dict)

    def _step(self, step: str, *what: Any) -> None:
        self.calls.append((step, *what))
        if step in self.fail:
            raise self.fail[step]

    def fleet(self, all: bool = False) -> Any:
        return SimpleNamespace(cards=tuple(self.cards))

    def hosts(self) -> list:
        return self.hosts_rows

    def settings(self) -> dict:
        return {"values": {"concierge-escalate": self.saved}}

    def complete_dir(self, host: str | None = None, path: str = "") -> Any:
        return SimpleNamespace(exists=host is not None or Path(path).expanduser().is_dir())

    def start_options(self, host: str | None = None, kind: str | None = None) -> Any:
        kinds = [
            SimpleNamespace(id="claude", default=True),
            SimpleNamespace(id="codex", default=False),
        ]
        return SimpleNamespace(kinds=kinds)

    def start(self, spec: Any) -> Any:
        self._step("start", spec)
        new = card("claude-900001", str(spec.cwd), kind=spec.kind, host=spec.host or "box1")
        new.started_by = "person"  # as core says of a start by a person's click
        self.cards.append(new)
        return new

    def agent(self, ref: str) -> Any:
        found = next((c for c in self.cards if c.ref == ref), None)
        if found is None:
            raise NotFound("no such agent")
        keys = ("host", "cwd", "state", "state_since", "started_by", "question")
        record = {k: getattr(found, k) for k in keys}
        record["session_id"] = "s1" if self.ready else None
        return SimpleNamespace(card=found, record=record)

    def upload(self, ref, name, chunks, length, batch, actor) -> Any:
        data = b"".join(chunks)
        assert len(data) == length
        self._step("upload", ref, name)
        batch = batch or "20300317-174640-abcdef"
        self.uploaded[name] = data
        rel = f".orberad/uploads/{batch}/{name}"
        return SimpleNamespace(dir=batch, name=name, rel=rel, bytes=length)

    def act(self, ref: str, action: str, args: dict, actor: Actor) -> dict:
        self._step("act", ref, action, args)
        return {"sent": True}

    def steps(self) -> list[str]:
        return [c[0] for c in self.calls]

    def sent(self) -> list[dict]:
        return [c[3] for c in self.calls if c[0] == "act"]


class _Store(JsonStore):
    pass


class Api:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.settings: dict[str, Any] = {}
        self.events: list = []
        self.clock = SimpleNamespace(now=lambda: self.now)
        self.now = NOW

    def store(self, name: str) -> JsonStore:
        return _Store(self.root / f"{name}.json")

    def journal(self) -> Any:
        return SimpleNamespace(append=self.events.append)


class Handle(app.App):
    """The plugin's App over the fakes; ``repo`` is a directory of the test."""

    def __init__(self, root: Path, **config: Any) -> None:
        self.repo = root / "demo-project"
        self.repo.mkdir(parents=True, exist_ok=True)
        self.fake = Backend()
        self.said = Threads()
        self.config = {
            "plugins.concierge-escalate.repos": [{"path": str(self.repo)}],
            "plugins.concierge.models_on": True,
        }
        self.config.update(config)
        booted = SimpleNamespace(
            config=SimpleNamespace(get=lambda name, default=None: self.config.get(name, default)),
            services=SimpleNamespace(get=self._service),
        )
        super().__init__(Api(root / "state"), booted)

    def _service(self, name: str, rng: str | None = None) -> Any:
        return {"core.backend": self.fake, "concierge.threads": self.said}.get(name)

    def notes(self) -> list[dict]:
        return [json.loads(text) for _, _, text in self.said.notes]


__all__ = ["GOOD", "NOW", "PERSON", "Handle", "Refused", "card", "make_turn"]
