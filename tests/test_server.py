"""The whole flow on a real server: a turn that failed, the dry run, the confirm, an agent in the
checkout that got what was shown, and what does not count as this plugin's own."""

from __future__ import annotations

import json
import os
import signal
from pathlib import Path

import pytest
from orberad.kernel.paths import Paths
from orberad.model.records import RecordStore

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


def label(server: Real, ref: str, eid: str) -> None:
    """Write this plugin's label into the record, as any process of the account can: the New form
    takes none."""
    refs = {"concierge_escalate": eid}
    store = RecordStore(Paths.from_env({"ORBERAD_HOME": str(server.home)}), host="box1")
    store.set_fields(ref.partition("/")[2], {"refs": refs}, source="test")
    assert server.get(f"/api/agents/{ref}")["record"]["refs"] == refs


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


def test_a_persons_agent_that_claims_to_be_ours_counts_as_a_persons_only(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    forged = real.agent("pretend")
    label(real, forged, "ce-300317-174640-0a1b")
    made = real.preview(turn["id"])
    assert [(a["ref"], a["by"]) for a in made["agents"]] == [(forged, "person")]
    assert made["target"]["mode"] == "new" and made["today"]["n"] == 0 and made["sent"] is None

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
    label(real, real.agent("it must be me"), made["id"])
    again = real.preview(turn["id"])
    assert "look at the agents list" in again["blocked"]
    assert [a["by"] for a in again["agents"]] == ["person"] and again["today"]["n"] == 1
    assert real.said_of(turn["id"])["entry"]["status"] == "unclear"
    anew = real.preview(turn["id"], anew=True)
    assert anew["blocked"] is None
    assert real.confirm(turn["id"], anew, anew=True)["status"] == "sent"


def _now() -> str:
    from orberad.kernel.clock import iso

    return iso()


def test_an_agent_started_by_the_new_form_is_offered_and_gets_it(real, tmp_path) -> None:
    turn = real.ask("draw a logo for demo-project")
    ref = real.agent("tidy the docs folder")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (real.project / "way-out").symlink_to(outside)
    far = real.agent("something else", cwd=str(real.project / "way-out"))
    made = real.preview(turn["id"])
    assert [(a["ref"], a["by"]) for a in made["agents"]] == [(ref, "person")]
    assert "no longer idle" in real.preview(turn["id"], agent=far)["blocked"]
    made = real.preview(turn["id"], agent=ref)
    assert made["target"]["cwd"] == str(real.project.resolve())
    assert real.confirm(turn["id"], made)["status"] == "sent"
    arrived(real, ref, made)
    assert real.cards()[ref]["started_by"] == "person"


@pytest.mark.parametrize("what", ["asks", "wants-permission", "killed"])
def test_a_persons_agent_that_moved_on_after_the_dry_run_gets_nothing(real, what) -> None:
    turn = real.ask("draw a logo for demo-project")
    ref = real.agent("tidy the docs folder")
    made = real.preview(turn["id"], agent=ref)
    if what == "killed":  # and nobody has looked at its pane since
        os.kill(real.get(f"/api/agents/{ref}")["record"]["pid"], signal.SIGKILL)
        path, body = f"{CE}/confirm", {"turn": turn["id"], "agent": ref, "confirm": True}
        body |= {"id": made["id"], "digest": made["digest"]}
        body |= {"expect_since": made["target"]["state_since"], "via": "click"}
        reply = real.owner.post(path, body)
        assert reply.status == 409 or reply.json()["status"] == "started", reply.body
    else:
        text = "/ask which one? | a | b" if what == "asks" else '/perm Bash {"command": "ls"}'
        real.post(f"/api/agents/{ref}/send", {"text": text})
        waits = "waiting_input" if what == "asks" else "needs_permission"
        until(lambda: real.cards()[ref]["state"] == waits)
        real.confirm(turn["id"], made, status=409)
        assert real.said_of(turn["id"])["entry"] is None
    assert made["id"] not in real.said(ref)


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
