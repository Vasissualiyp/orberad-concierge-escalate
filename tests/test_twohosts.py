"""The same flow with the checkout on another machine: a new agent and then the idle one, files
byte for byte, the machine down before and in the middle, an answer that got lost."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from concierge_tree import needs_concierge
from realserver import until
from twomachines import Two

pytestmark = needs_concierge
PAUSE_S = 2.5  # the dry run has a rate of its own
MAYBE = "The message may have arrived already"


@pytest.fixture
def two(tmp_path, isolated, real_tmux_bin):
    made = Two(tmp_path)
    try:
        yield made
    finally:
        made.stop()


def test_a_checkout_on_another_machine(two) -> None:
    turn = two.ask("draw a logo for demo-project")
    made = two.preview(turn["id"])
    assert made["target"]["host"] == "box2" and made["blocked"] is None
    assert made["dir"] == f"box2:{two.project}/.orberad/uploads/<batch>/"
    result = two.confirm(turn["id"], made)
    assert result["status"] == "sent", result
    ref = result["ref"]
    assert ref.startswith("box2/")
    expected = two.files(made)
    until(lambda: expected in two.said(ref))

    two.restart()  # the confirm rate is two a minute
    two.idle(ref)
    # box2 has told the agent's session by now, and its ref is still the one of the start
    assert two.get(f"/api/agents/{ref}")["record"]["session_id"]
    assert two.said_of(turn["id"])["entry"]["ref"] == ref
    second = two.ask("then draw a small one")
    made = two.preview(second["id"], agent=ref)
    assert [a["ref"] for a in made["agents"]] == [ref]
    assert made["dir"].startswith(f"box2:{two.project}")
    assert two.confirm(second["id"], made)["status"] == "sent"
    two.files(made)
    assert list(two.cards()) == [ref]


def test_the_machine_down_before_and_in_the_middle(two) -> None:
    turn = two.ask("draw a logo for demo-project")
    early = two.preview(turn["id"])
    two.two.set_down("box2", True)
    down = until(lambda: _down(two, turn["id"]))
    assert "box2" in down["blocked"] and down["repos"][0]["up"] is False
    two.confirm(turn["id"], early, status=409)
    assert two.said_of(turn["id"])["entry"] is None
    two.two.set_down("box2", False)
    until(lambda: _up(two, turn["id"]))

    two.restart()
    two.cut.write_text("upload")
    made = two.preview(turn["id"])
    result = two.confirm(turn["id"], made)
    assert result["status"] == "started" and result["ref"].startswith("box2/"), result
    assert two.said_of(turn["id"])["entry"]["status"] == "started"
    two.cut.write_text("")
    two.two.set_down("box2", False)

    two.restart()
    again = until(lambda: _ready_again(two, turn["id"]))
    assert again["id"] == made["id"] and again["today"]["n"] == 1
    done = two.confirm(turn["id"], again)
    assert done["status"] == "sent" and done["ref"] == result["ref"], done
    expected = two.files(again)
    until(lambda: expected in two.said(done["ref"]))
    assert list(two.cards()) == [result["ref"]]


def _down(two: Two, turn: str) -> dict | None:
    time.sleep(PAUSE_S)
    made = two.preview(turn)
    return made if made["blocked"] else None


def _ready_again(two: Two, turn: str) -> dict | None:
    time.sleep(PAUSE_S)
    made = two.preview(turn, again=True)
    return made if not made["blocked"] else None


def _up(two: Two, turn: str) -> bool:
    time.sleep(PAUSE_S)
    return two.preview(turn)["blocked"] is None


def test_a_lost_answer_and_a_killed_server_warn_before_send_again(two, tmp_path) -> None:
    turn = two.ask("draw a logo for demo-project")
    two.lost.write_text("call act")
    result = two.confirm(turn["id"], two.preview(turn["id"]))
    assert (result["status"], result["maybe"]) == ("started", True), result
    ref = result["ref"]
    two.lost.write_text("")
    two.two.set_down("box2", False)
    two.restart()
    again = until(lambda: _ready_again(two, turn["id"]))
    assert MAYBE in again["warnings"][0] and again["target"]["ref"] == ref
    assert again["id"] in two.said(ref)  # it did arrive

    second = two.ask("then draw a small one")
    shown = two.killed_in_a_send(second["id"], "after", tmp_path / "hangs")
    entry = two.said_of(second["id"])["entry"]
    assert (entry["status"], entry["error"], entry["maybe"]) == ("started", "interrupted", True)
    again = until(lambda: _ready_again(two, second["id"]))
    assert MAYBE in again["warnings"][0] and again["target"]["ref"] == entry["ref"]
    done = two.confirm(second["id"], again)
    assert (done["status"], done["ref"]) == ("sent", entry["ref"])
    two.files(shown)
    assert sorted(two.cards()) == sorted([ref, entry["ref"]])


def test_an_agent_that_moved_into_a_worktree_on_the_other_machine(two) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(two.project.parent)}

    def git(*args: str) -> None:
        who = ["-c", "user.name=alice", "-c", "user.email=alice@example.com"]
        subprocess.run(["git", *who, *args], check=True, capture_output=True, env=env)

    git("init", "-q", str(two.project))
    git("-C", str(two.project), "commit", "-q", "--allow-empty", "-m", "start")
    tree, other = (two.project.parent / name for name in ("demo-project-logo", "elsewhere"))
    git("-C", str(two.project), "worktree", "add", "-q", str(tree))
    other.mkdir()

    turn = two.ask("draw a logo for demo-project")
    ref = two.confirm(turn["id"], two.preview(turn["id"]))["ref"]
    second = two.ask("then draw a small one")
    two.idle(ref)
    _moves(two, ref, other)
    assert until(lambda: _seen_in(two, ref, other)) and two.preview(second["id"])["agents"] == []
    _moves(two, ref, tree)
    until(lambda: _seen_in(two, ref, tree))
    two.idle(ref)
    made = two.preview(second["id"], agent=ref)
    assert made["blocked"] is None and made["dir"].startswith(f"box2:{tree}/")
    result = two.confirm(second["id"], made)
    assert (result["status"], result["ref"]) == ("sent", ref), result
    (request,) = (tree / ".orberad" / "uploads").rglob("REQUEST.md")
    assert request.read_text() == made["files"]["REQUEST.md"]["text"]


def _moves(two: Two, ref: str, cwd: Path) -> None:
    """What the hook of an agent says when its session goes on in another directory."""
    event = {"session_id": "a-new-session", "source": "resume", "cwd": str(cwd)}
    env = {**two.two.env["box2"], "ORBERAD_AGENT": ref.partition("/")[2]}
    hook = [sys.executable, "-P", "-m", "orberad.hook", "fake", "SessionStart"]
    subprocess.run(hook, input=json.dumps(event).encode(), env=env, check=True)


def _seen_in(two: Two, ref: str, cwd: Path) -> bool:
    time.sleep(0.5)
    return two.cards()[ref]["cwd"] == str(cwd)
