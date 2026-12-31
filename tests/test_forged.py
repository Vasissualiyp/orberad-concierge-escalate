"""Agents that an agent or an unknown caller starts on the command line, in the checkout. Core
refuses them this plugin's label and origin; with both written into the record, as any process of
the account can, they are nobody to this plugin, on any of its ways."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from orberad.hosts import protocol
from orberad.kernel.paths import Paths
from orberad.model.records import RecordStore
from orberad.testing.web import PERSON

from concierge_tree import needs_concierge
from realserver import FORGE, Real, until

pytestmark = needs_concierge
# ORBERAD_AGENT as core reads it: an agent's key, or something that names no agent it knows
CALLERS = {"agent": "fake-000000000001", "unknown": "not a key"}
CLAIM = "ce-300317-174640-0a1b"


@pytest.fixture
def real(tmp_path, isolated, real_tmux_bin):
    server = Real(tmp_path)
    server.start()
    try:
        yield server
        assert "Traceback" not in server.server.stderr, server.server.stderr
    finally:
        server.stop()


def forge(real: Real, caller: str, eid: str) -> str:
    """The ref of an idle agent in the checkout that says it was started for `eid`."""
    start = ("new", "-k", "fake", "-C", str(real.project), "--json", "good morning")
    claims = ("--ref", f"concierge_escalate={eid}", "--origin", "concierge-escalate")
    by = {"ORBERAD_AGENT": CALLERS[caller]}
    done = real.orberad(*start, *claims, env=by)
    assert done.returncode == 3 and "inside_agent" in done.stderr, done.stderr
    done = real.orberad(*start, env=by)
    assert done.returncode == 0, done.stderr
    ref = json.loads(done.stdout)["card"]["ref"]
    real.idle(ref)
    labels = {"refs": {"concierge_escalate": eid}, "origin": "concierge-escalate"}
    store = RecordStore(Paths.from_env({"ORBERAD_HOME": str(real.home)}), host="box1")
    store.set_fields(ref.partition("/")[2], labels, source="test")
    record = real.get(f"/api/agents/{ref}")["record"]
    assert record["refs"] == {"concierge_escalate": eid}
    assert record["origin"] == "concierge-escalate"
    assert (record["spawned_by"] == "unknown") is (caller == "unknown")
    return ref


@pytest.mark.parametrize("caller", CALLERS)
def test_a_forged_agent_is_not_offered_not_taken_and_changes_nothing(real, caller) -> None:
    turn = real.ask("draw a logo for demo-project")
    forged = forge(real, caller, CLAIM)
    made = real.preview(turn["id"])
    assert made["agents"] == [] and made["blocked"] is None and made["sent"] is None
    assert made["today"]["n"] == 0
    named = real.preview(turn["id"], agent=forged)
    assert "no longer idle" in named["blocked"]
    since = real.cards()[forged]["state_since"]
    real.confirm(turn["id"], named, status=409, expect_since=since)
    # nor with the dry run of a new agent and the forged one put in its place
    swapped = {"repo": None, "choice": None, "agent": forged, "expect_since": since}
    real.confirm(turn["id"], made, status=409, **swapped)
    assert real.said_of(turn["id"])["entry"] is None and list(real.cards()) == [forged]
    assert CLAIM not in real.said(forged) and "attached" not in real.said(forged)


@pytest.mark.parametrize("caller", CALLERS)
def test_send_again_and_the_count_do_not_follow_a_forged_agent(real, caller, tmp_path) -> None:
    turn = real.ask("draw a logo for demo-project")
    shown = real.killed_in_a_send(turn["id"], "before", tmp_path / "hangs")
    entry = real.said_of(turn["id"])["entry"]
    assert (entry["id"], entry["status"]) == (shown["id"], "started")
    forged = forge(real, caller, entry["id"])  # it knows the id from the files in the checkout
    made = real.preview(turn["id"], again=True, agent=forged)
    assert made["target"]["ref"] == entry["ref"] != forged
    assert [a["ref"] for a in made["agents"]] == [entry["ref"]]
    assert made["today"]["n"] == 1
    done = real.confirm(turn["id"], made, agent=forged)
    assert (done["status"], done["ref"]) == ("sent", entry["ref"])
    until(lambda: made["id"] in real.said(entry["ref"]))
    assert "attached" not in real.said(forged)


def test_a_start_relayed_as_a_persons_is_nobodys(real) -> None:
    """`orberad node call` takes any request, also one that says a person clicked."""
    turn = real.ask("draw a logo for demo-project")
    actor = {"surface": "web", "human": True, "agent": None, "role": "owner", "via": "click"}
    spec = {"kind": "fake", "cwd": str(real.project), "prompt": "hi", "started_by": "person"}
    asked = protocol.request("start", {"actor": actor, "spec": spec}, sender="box2")
    for env in ({}, {"ORBERAD_AGENT": CALLERS["agent"]}):
        done = subprocess.run(
            [sys.executable, "-P", "-c", PERSON, "node", "call", "start"],
            input=asked,
            env={**os.environ, **real.env, **env},
            capture_output=True,
            timeout=90,
            check=False,
        )
        made = protocol.parse_answer(done.stdout, host="box1")["agent"]
        ref = f"box1/{made['key']}"
        real.idle(ref)
        assert real.cards()[ref]["started_by"] == ("agent" if env else "cli")
        shown = real.preview(turn["id"], agent=ref)
        assert shown["agents"] == [] and "no longer idle" in shown["blocked"]


def test_no_command_and_no_route_sends_for_an_agent(real) -> None:
    turn = real.ask("draw a logo for demo-project")
    made = real.preview(turn["id"])
    for caller in CALLERS.values():
        inside = real.orberad(
            "concierge-escalate", "--turn", turn["id"], env={"ORBERAD_AGENT": caller}
        )
        assert inside.returncode == 3 and "REQUEST" not in inside.stdout
    stranger = type(real.owner)(real.server.url)  # no session at all
    body = {"turn": turn["id"], "id": made["id"], "digest": made["digest"], "confirm": True}
    for path in ("preview", "confirm"):
        said = stranger.post(
            f"/api/x/concierge-escalate/{path}",
            {**body, "via": "click"},
            {"x-orberad-via": "click"},
        )
        assert said.status in (401, 403), (path, said.status)
    assert stranger.get(f"/api/x/concierge-escalate/state?turns={turn['id']}").status == 401
    note = json.dumps({"ref": "box1/fake-000000000001", "sid": "000001", "status": "sent"})
    assert real.orberad("forge-note", turn["id"], note, env=FORGE).returncode == 0
    assert real.said_of(turn["id"])["entry"] is None and real.cards() == {}
