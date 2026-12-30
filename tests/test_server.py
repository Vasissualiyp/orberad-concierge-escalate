"""The whole flow on a real server: a turn that failed, the dry run, the confirm, an agent in the
checkout that got what was shown, and what does not count as this plugin's own."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from concierge_tree import needs_concierge
from realserver import CE, FORGE, Real, until

pytestmark = needs_concierge


@pytest.fixture
def real(tmp_path, isolated, real_tmux_bin):
    server = Real(tmp_path)
    server.start()
    try:
        yield server
        assert "Traceback" not in server.server.stderr, server.server.stderr
    finally:
        server.stop()


def entries(server: Real) -> list[dict]:
    (path,) = server.home.rglob("concierge-escalate/entries.json")
    return json.loads(path.read_text(encoding="utf-8"))["entries"]


def session(server: Real, ref: str) -> str:
    return server.get(f"/api/agents/{ref}")["record"]["session_id"]


def arrived(server: Real, ref: str, made: dict) -> None:
    """The agent got exactly the shown message, and the files are what was shown."""
    until(lambda: made["id"] in server.said(ref))
    card = server.cards()[ref]
    uploads = Path(card["cwd"]) / ".orberad" / "uploads"
    (batch,) = {p.parent for p in uploads.rglob("*.md") if made["id"] in p.read_text("utf-8")} or {
        p.parent for p in uploads.rglob("REQUEST.md")
    }
    for name, shown in made["files"].items():
        assert (batch / name).read_bytes() == shown["text"].encode()
    expected = made["prompt"].replace("<batch>", batch.name)
    said = server.said(ref)
    assert expected in said, said


def test_a_failed_turn_goes_to_a_new_agent_and_then_to_the_idle_one(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    found = real.said_of(turn["id"])
    assert "says_cannot" in found["reasons"] and found["entry"] is None

    made = real.preview(turn["id"], note="use the colours of the docs")
    assert made["target"]["mode"] == "new" and made["blocked"] is None
    assert made["target"]["path"] == str(real.project) and made["agents"] == []
    assert real.cards() == {} and made["today"] == {"n": 0, "cap": 5}

    result = real.confirm(turn["id"], made, note="use the colours of the docs")
    assert result["status"] == "sent", result
    ref = result["ref"]
    assert real.cards()[ref]["cwd"] == str(real.project.resolve())
    arrived(real, ref, made)
    assert "use the colours of the docs" in real.said(ref)
    notes = next(t for t in real.turns() if t["id"] == turn["id"])["notes"]
    assert json.loads(notes["concierge-escalate"]["text"])["ref"] == ref

    # the ref core answered at the start stays the agent's, also once its session is known
    assert session(real, ref)
    real.restart()
    assert session(real, ref) and list(real.cards()) == [ref]
    entry = real.said_of(turn["id"])["entry"]
    assert (entry["status"], entry["ref"]) == ("sent", ref)
    assert "already sent" in real.preview(turn["id"])["blocked"]

    real.idle(ref)
    second = real.ask("then draw a small one")
    made = real.preview(second["id"], agent=ref)
    assert [a["ref"] for a in made["agents"]] == [ref]
    assert made["target"]["mode"] == "reuse" and made["today"]["n"] == 1
    result = real.confirm(second["id"], made)
    assert result["status"] == "sent" and result["ref"] == ref
    assert list(real.cards()) == [ref]
    until(lambda: made["id"] in real.said(ref))
    assert result["today"]["n"] == 2


def test_replay_wrong_digest_and_a_changed_agent_are_refused(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    made = real.preview(turn["id"])
    real.confirm(turn["id"], made, status=409, digest="0" * 16)
    real.confirm(turn["id"], made, status=409, note="written in a second tab")
    assert real.cards() == {}
    real.restart()  # the confirm rate is two a minute
    first_tab = real.preview(turn["id"])
    result = real.confirm(turn["id"], made)
    assert result["status"] == "sent"
    for stale in (made, first_tab):  # a replay, and the second tab
        real.restart()
        answer = real.confirm(turn["id"], stale, status=409)
        assert "already sent" in json.dumps(answer) or "stale" in json.dumps(answer)
    assert len(real.cards()) == 1 and len(entries(real)) == 1


def test_an_agent_that_only_claims_to_be_ours_is_not(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    forged = real.agent(
        "pretend",
        refs={"concierge_escalate": "ce-300317-174640-0a1b"},
    )
    assert forged in real.cards()
    made = real.preview(turn["id"])
    assert made["agents"] == [] and made["today"]["n"] == 0 and made["blocked"] is None
    named = real.preview(turn["id"], agent=forged)
    assert "no longer idle" in named["blocked"]
    since = real.cards()[forged]["state_since"]
    real.confirm(turn["id"], named, status=409, agent=forged, expect_since=since)
    assert real.said_of(turn["id"])["entry"] is None

    note = json.dumps({"ref": forged, "sid": "0a1b2c", "status": "sent"})
    done = real.orberad("forge-note", turn["id"], note, env=FORGE)
    assert done.returncode == 0, done.stderr
    assert real.said_of(turn["id"])["entry"] is None
    after = real.preview(turn["id"])
    assert after["blocked"] is None and after["sent"] is None and after["today"]["n"] == 0


def test_an_unclear_start_is_not_settled_by_an_agent_with_our_refs(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    made = real.preview(turn["id"])
    entry = {
        "id": made["id"], "turn": turn["id"], "at": _now(), "mode": "new", "status": "unclear",
        "repo": {"host": "", "path": str(real.project)}, "ref": None, "sid": None, "turns": 1,
    }  # fmt: skip
    state = real.home / "state" / "plugins" / "concierge-escalate"
    state.mkdir(parents=True, exist_ok=True)
    (state / "entries.json").write_text(json.dumps({"v": 1, "entries": [entry]}))
    real.agent("it must be me", refs={"concierge_escalate": made["id"]})
    again = real.preview(turn["id"])
    assert "look at the agents list" in again["blocked"]
    assert again["agents"] == [] and again["today"]["n"] == 1
    assert real.said_of(turn["id"])["entry"]["status"] == "unclear"
    anew = real.preview(turn["id"], anew=True)
    assert anew["blocked"] is None
    assert real.confirm(turn["id"], anew, anew=True)["status"] == "sent"


def _now() -> str:
    from orberad.kernel.clock import iso

    return iso()


def test_agents_are_refused_and_the_command_only_shows(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    done = real.orberad("concierge-escalate", "--turn", turn["id"])
    assert done.returncode == 0, done.stderr
    assert "Nothing was sent. Sending is confirmed on the page: http://127.0.0.1:" in done.stdout
    assert "--- REQUEST.md ---" in done.stdout and "prompt:" in done.stdout
    data = real.orberad("concierge-escalate", "--json", "--kind", "fake")
    found = json.loads(data.stdout)
    assert found["dry_run"] is True and found["turn"] == turn["id"]
    assert found["confirm_at"].endswith("/app/dock/concierge")
    inside = real.orberad("concierge-escalate", env={"ORBERAD_AGENT": "box1/fake-000000000001"})
    assert inside.returncode == 3 and "agent" in inside.stderr
    assert real.cards() == {}


def test_the_checkout_is_set_in_the_config_file_only(real) -> None:
    body = {"owner": "concierge-escalate", "values": {"repos": [{"path": "/elsewhere"}]}}
    made = real.owner.post("/api/settings", {"via": "click", **body}, {"x-orberad-via": "click"})
    assert made.status == 400 and "config file" in made.body.decode(), (made.status, made.body)
    assert real.get(f"{CE}/state")["on"] is True
    turn = real.ask("draw a logo for demo-project")
    assert real.preview(turn["id"])["target"]["path"] == str(real.project)
    for field in ("path", "host", "cwd"):
        real.preview(turn["id"], status=400, **{field: "/elsewhere"})
