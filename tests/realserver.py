"""A real ``orberad web serve`` with the real backend: a home of its own, this plugin and the
concierge from ``[plugins] paths``, core's fake agent in real panes and the concierge's scripted
engine."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from orberad.testing import plugins
from orberad.testing.web import PERSON, ServerProcess, pair

from concierge_tree import REPO, TREE

TESTS = REPO / "tests"
CC = "/api/x/concierge"
CE = "/api/x/concierge-escalate"
CANNOT = "I am not able to draw a logo: none of my tools makes pictures."


def until(condition, seconds: float = 40.0):
    deadline = time.monotonic() + seconds
    while True:
        found = condition()
        if found:
            return found
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.05)


def _value(value: Any) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k} = {_value(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    return json.dumps(value)  # a JSON string, number or boolean is a TOML one


def write_config(home: Path, tables: dict[str, dict]) -> None:
    lines = []
    for name, table in tables.items():
        lines += [f"[{name}]", *(f"{k} = {_value(v)}" for k, v in table.items())]
    path = home / "config" / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(old + "\n".join(lines) + "\n", encoding="utf-8")


def concierge_settings(script: Path, dump: Path) -> dict[str, Any]:
    return {
        "models_on": True,
        "engine_order": ["claude"],
        "claude_command": [sys.executable, str(TREE / "tests" / "fakeengine.py")],
        "timezone": "UTC",
        "env": {"CC_FAKE_SCRIPT": str(script), "CC_FAKE_DUMP": str(dump)},
    }


FORGE = {"ORBERAD_CONTRIB": "forge:contributor", "PYTHONPATH": str(TESTS)}


class Person:
    """What a person does on the pages of a server; ``owner`` is a paired session."""

    owner: Any
    server: Any

    def restart(self, **env: str) -> None:
        """On the same port, so the session stays; `env` is for this one server."""
        raise NotImplementedError

    def get(self, path: str, status: int = 200) -> Any:
        made = self.owner.get(path)
        assert made.status == status, (path, made.status, made.body)
        return made.json()

    def post(self, path: str, body: dict, status: int = 200) -> Any:
        made = self.owner.post(path, {"via": "click", **body}, {"x-orberad-via": "click"})
        assert made.status == status, (path, made.status, made.body)
        return made.json()

    def turns(self) -> list[dict]:
        return self.get(f"{CC}/state")["thread"]["turns"]

    def ask(self, text: str) -> dict:
        """The turn, finished."""
        turn = self.post(f"{CC}/ask", {"text": text}, 202)["turn"]
        return until(
            lambda: next(
                (t for t in self.turns() if t["id"] == turn and t["state"] != "running"), None
            )
        )

    def preview(self, turn: str, status: int = 200, **more) -> dict:
        return self.post(f"{CE}/preview", {"turn": turn, **more}, status)

    def confirm(self, turn: str, made: dict, status: int = 200, **more) -> dict:
        body = {"turn": turn, "id": made["id"], "digest": made["digest"], "confirm": True}
        target = made.get("target", {})
        if target.get("mode") == "new":
            body.update(repo=target["repo"], choice=target["choice"])
        elif target.get("mode") == "reuse":
            body.update(agent=target["ref"], expect_since=target.get("state_since"))
        elif target.get("mode") == "again":
            body.update(again=True, expect_since=target["state_since"])
        body.update(more)
        return self.post(f"{CE}/confirm", body, status)

    def killed_in_a_send(self, turn: str, when: str, mark: Path) -> dict:
        """Confirm on a server that hangs `when` ("before" or "after") the message goes, kill it
        there, start a sound one; returns the dry run that was confirmed."""
        self.restart(**FORGE, FORGE_HANG=f"{when}:{mark}")
        made = self.preview(turn)

        def press() -> None:
            with contextlib.suppress(OSError, http.client.HTTPException):
                self.confirm(turn, made)

        pressed = threading.Thread(target=press)
        pressed.start()
        until(mark.exists)
        assert self.said_of(turn)["entry"]["status"] == "sending"
        self.server.process.kill()
        pressed.join()
        self.restart()
        return made

    def said_of(self, turn: str) -> dict:
        return self.get(f"{CE}/state?turns={turn}")["turns"][turn]

    def cards(self) -> dict[str, dict]:
        return {c["ref"]: c for c in self.get("/api/fleet?all=1")["cards"]}

    def idle(self, ref: str) -> dict:
        return until(lambda: self._in_state(ref, "done", "idle"))

    def _in_state(self, ref: str, *states: str) -> dict | None:
        card = self.cards().get(ref)
        return card if card and card["state"] in states else None

    def said(self, ref: str) -> str:
        """Everything of the agent's conversation, both sides."""
        page = self.get(f"/api/agents/{ref}/transcript?limit=50")
        return "\n".join(t.get("text") or "" for t in page["turns"])


class Real(Person):
    def __init__(self, root: Path, *, tilde: bool = False) -> None:
        """With `tilde` the server's HOME is `root` and the checkout is configured as
        ``~/demo-project``, so that pictures show no directory of this machine."""
        self.home = root / "orberad"
        self.project = root / "demo-project"
        self.project.mkdir(parents=True)
        self.script_file = root / "script.json"
        self.dump_file = root / "dump.jsonl"
        self.script([{"text": CANNOT}, {"result": "", "cost": 0}])
        plugins.home_with([TREE, REPO], self.home)  # [plugins] paths, as a person would add them
        write_config(
            self.home,
            {
                "plugins.concierge": concierge_settings(self.script_file, self.dump_file),
                "plugins.concierge-escalate": {
                    "repos": [{"path": "~/demo-project" if tilde else str(self.project)}],
                    "choices": [{"kind": "fake", "model": "", "label": "Fake"}],
                },
                "harness.fake": {"work_s": 0.05},
            },
        )
        self.env = {"ORBERAD_HOME": str(self.home), "ORBERAD_HOST_NAME": "box1"}
        if tilde:
            self.env["HOME"] = str(root)
        self.server: Any = None
        self.owner: Any = None

    def start(self, **env: str) -> None:
        """The first start pairs the owner."""
        port = None if self.server is None else self.server.port
        self.server = ServerProcess(env={**self.env, **env}, port=port)
        if self.owner is None:
            self.owner = pair(self.server.url, self.server.pair_link)

    def stop(self) -> None:
        if self.server is not None:
            self.server.stop()

    def restart(self, **env: str) -> None:
        self.stop()
        self.start(**env)

    def script(self, steps: list) -> None:
        self.script_file.write_text(json.dumps(steps), encoding="utf-8")

    def agent(self, prompt: str, **body) -> str:
        """A fake agent in a pane of its own, started by no plugin, after it has answered: what
        the New form does with a person's click, so core records a person."""
        given = {"kind": "fake", "cwd": str(self.project), "prompt": prompt, **body}
        ref = self.post("/api/new", given)["card"]["ref"]
        self.idle(ref)
        return ref

    def orberad(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        """The command line as the person at it: the tests may run inside an agent."""
        return subprocess.run(
            [sys.executable, "-P", "-c", PERSON, *args],
            env={**os.environ, **self.env, **(env or {})},
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
