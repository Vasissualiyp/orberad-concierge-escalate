"""The dry run and the confirm, over stand-ins for the threads and the backend."""

from __future__ import annotations

import dataclasses
import fcntl
import os
import subprocess

import pytest
from orberad.kernel.errors import NotFound, RateLimited

from fakes import PERSON, Handle, Refused, card
from orberad_concierge_escalate import ccescalate, ccrender, ccrepos, ccsteps
from orberad_concierge_escalate.conf import Conf, Repo

Request = ccescalate.Request


@pytest.fixture
def handle(tmp_path, monkeypatch) -> Handle:
    monkeypatch.setattr(ccsteps, "READY_S", 0.3)
    monkeypatch.setattr(ccsteps.ccrepos.inventory, "own", lambda: "box1")
    return Handle(tmp_path)


def preview(handle, req):
    return ccescalate.build(handle, req).preview


def confirm(handle, req, made=None, **over):
    made = made or preview(handle, req)
    given = {
        "eid": made["id"],
        "digest": made["digest"],
        "expect_since": made["target"].get("state_since"),
    }
    given.update(over)
    return ccsteps.run(handle, req, over.pop("actor", PERSON), **{
        k: given[k] for k in ("eid", "digest", "expect_since")
    })  # fmt: skip


def test_a_dry_run_offers_a_new_agent_and_writes_nothing(handle) -> None:
    turn = handle.said.add(q="the word quokka stays out of the message")
    made = preview(handle, Request(turn["id"]))
    assert "quokka" not in made["prompt"]
    assert "quokka" in made["files"]["thread.md"]["text"]
    assert set(made) == {
        "dry_run", "id", "turn", "turns", "reasons", "reason_lines", "target", "repos",
        "choices", "agents", "dir", "prompt", "files", "stats", "warnings", "blocked",
        "digest", "today", "sent",
    }  # fmt: skip
    assert ccrender.ID_RE.fullmatch(made["id"]) and made["dry_run"] is True
    assert made["target"] == {
        "mode": "new", "repo": 0, "host": "", "path": str(handle.repo), "choice": 0,
        "kind": "claude", "model": "",
    }  # fmt: skip
    assert made["blocked"] is None and made["sent"] is None
    assert made["today"] == {"n": 0, "cap": 5}
    files = made["files"]
    assert files["REQUEST.md"]["bytes"] == len(files["REQUEST.md"]["text"].encode())
    assert made["stats"]["bytes"] == files["REQUEST.md"]["bytes"] + files["thread.md"]["bytes"]
    assert made["dir"] == f"{handle.repo}/.orberad/uploads/<batch>/"
    assert len(made["digest"]) == 16
    assert handle.fake.calls == [] and handle.ledger.entries() == []


def test_build_refuses_turns_choices_and_notes(handle) -> None:
    turn = handle.said.add()
    agent_turn = handle.said.add(engine="agent")
    with pytest.raises(NotFound):
        preview(handle, Request("ct-ffffffffff"))
    with pytest.raises(NotFound):
        preview(handle, Request("../../etc"))
    with pytest.raises(Refused, match="not an answer of the concierge"):
        preview(handle, Request(agent_turn["id"]))
    with pytest.raises(Refused, match="references"):
        preview(handle, Request(turn["id"], note="look at @agent:abc123"))
    with pytest.raises(Refused, match="limited to 1000"):
        preview(handle, Request(turn["id"], note="x" * 1001))
    with pytest.raises(Refused, match="no such checkout"):
        preview(handle, Request(turn["id"], repo=4))
    assert "can be started there" in preview(handle, Request(turn["id"], choice=7))["blocked"]


def test_configured_choices_and_denied_models(handle) -> None:
    turn = handle.said.add()
    handle.api.settings["choices"] = [
        {"kind": "codex", "model": "", "label": "Codex"},
        {"kind": "claude", "model": "banned-model", "label": "No"},
        {"kind": "nothing", "model": "", "label": "No harness"},
    ]

    def resolve(kind, model):
        if model == "banned-model":
            raise Refused("denied_model", "not this one")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ccescalate.models, "resolve", resolve)
        made = preview(handle, Request(turn["id"]))
    assert [c["label"] for c in made["choices"]] == ["Codex"]
    assert made["target"]["kind"] == "codex"


def test_no_checkout_configured_and_a_missing_directory(tmp_path) -> None:
    handle = Handle(tmp_path, **{"plugins.concierge-escalate.repos": []})
    turn = handle.said.add()
    with pytest.raises(NotFound, match="no checkout"):
        preview(handle, Request(turn["id"]))
    handle.config["plugins.concierge-escalate.repos"] = [{"path": str(tmp_path / "gone")}]
    made = preview(handle, Request(turn["id"]))
    assert "no such directory" in made["blocked"] and made["repos"][0]["up"] is False


def test_bad_repo_entries_are_dropped(handle) -> None:
    rows = [
        {"path": "relative"}, {"path": "/a\nb"}, {"host": "-oProxyCommand=x", "path": "/a"},
        "text", {"path": "~/demo-project/"},
    ]  # fmt: skip
    handle.config["plugins.concierge-escalate.repos"] = rows
    assert handle.conf().repos == (Repo(4, "", "~/demo-project"),)


def test_run_starts_an_agent_uploads_both_files_and_sends(handle) -> None:
    turn = handle.said.add(state="failed", answer="", error="timeout")
    req = Request(turn["id"], note="a dark variant too")
    made = preview(handle, req)
    result = confirm(handle, req, made)
    assert result["status"] == "sent" and result["sid"] == "900001"
    assert result["today"] == {"n": 1, "cap": 5}
    fake = handle.fake
    assert fake.steps() == ["start", "upload", "upload", "act"]
    spec = fake.calls[0][1]
    assert spec.prompt is None and str(spec.cwd) == str(handle.repo) and spec.host is None
    assert spec.refs == {"concierge_escalate": made["id"]}
    assert {n: d.decode() for n, d in fake.uploaded.items()} == {
        n: v["text"] for n, v in made["files"].items()
    }
    sent = fake.sent()[0]
    assert sent["expect_since"] == fake.cards[0].state_since
    assert [a["rel"].rsplit("/", 1)[1] for a in sent["attachments"]] == list(ccrender.NAMES)
    full = ccescalate.ccrender.uploads.compose(sent["text"], sent["attachments"])
    assert full == made["prompt"].replace("<batch>", "20300317-174640-abcdef")
    (entry,) = handle.ledger.entries()
    assert entry["turn"] == turn["id"] and entry["via"] == "click"
    assert not {"q", "answer", "note", "prompt", "text"} & set(entry)
    assert "dark variant" not in str(entry)
    assert handle.notes() == [{"ref": entry["ref"], "sid": "900001", "status": "sent"}]
    assert handle.api.events[0].data == {"id": turn["id"]}

    again = preview(handle, req)
    assert again["blocked"] == "already sent to 900001" and again["sent"]["status"] == "sent"
    with pytest.raises(Refused, match="already sent"):
        confirm(handle, req, again)


def test_run_is_bound_to_what_was_shown(handle) -> None:
    turn = handle.said.add()
    req = Request(turn["id"])
    made = preview(handle, req)
    for over in ({"digest": "0" * 16}, {"eid": "not-an-id"}):
        with pytest.raises(Refused):
            confirm(handle, req, made, **over)
    with pytest.raises(Refused, match="stale"):
        confirm(handle, dataclasses.replace(req, note="a second tab wrote this"), made)
    handle.said.rows[0]["answer"] = "The answer changed after the dry run was shown."
    with pytest.raises(Refused, match="stale"):
        confirm(handle, req, made)
    assert handle.fake.calls == [] and handle.ledger.entries() == []


def test_an_id_is_used_once(handle) -> None:
    first, second = handle.said.add(), handle.said.add()
    made = preview(handle, Request(first["id"]))
    confirm(handle, Request(first["id"]), made)
    with pytest.raises(Refused, match="stale"):
        confirm(handle, Request(second["id"]), made)


@pytest.mark.parametrize(
    "actor",
    [
        dataclasses.replace(PERSON, agent="box1/claude-1"),
        dataclasses.replace(PERSON, agent="unknown", human=False),
        dataclasses.replace(PERSON, human=False),
        dataclasses.replace(PERSON, surface="plugin:other"),
        dataclasses.replace(PERSON, role="viewer"),
        dataclasses.replace(PERSON, via=None),
        dataclasses.replace(PERSON, device=None),
    ],
    ids=["agent", "unknown-caller", "not-human", "plugin", "viewer", "no-via", "no-device"],
)
def test_only_a_person_on_a_device_confirms(handle, actor) -> None:
    turn = handle.said.add()
    req = Request(turn["id"])
    made = preview(handle, req)
    with pytest.raises(Refused):
        ccsteps.run(handle, req, actor, eid=made["id"], digest=made["digest"], expect_since=None)
    assert handle.fake.calls == []


def test_per_day_cap_and_one_at_a_time(handle) -> None:
    handle.api.settings["per_day"] = 1
    first, second = handle.said.add(), handle.said.add()
    made = preview(handle, Request(first["id"]))
    with handle.ledger.one_at_a_time():
        lock = handle.ledger._lock_path()
        with lock.open("a") as held, pytest.raises(OSError):
            fcntl.flock(held, fcntl.LOCK_SH | fcntl.LOCK_NB)
        with pytest.raises(Refused, match="one escalation at a time"):
            confirm(handle, Request(first["id"]), made)
    later = preview(handle, Request(second["id"]))
    confirm(handle, Request(first["id"]), made)
    assert "limit reached for today (1)" in preview(handle, Request(second["id"]))["blocked"]
    with pytest.raises(RateLimited, match=r"limit reached for today \(1\)"):
        confirm(handle, Request(second["id"]), later)
    handle.api.now += 86400
    assert preview(handle, Request(second["id"]))["blocked"] is None


def test_a_start_that_failed_counts_nothing_and_can_be_tried_again(handle) -> None:
    turn = handle.said.add()
    req = Request(turn["id"])
    handle.fake.fail["start"] = Refused("host_down", "off", status="off")
    with pytest.raises(Refused):
        confirm(handle, req)
    assert [e["status"] for e in handle.ledger.entries()] == ["failed"]
    assert handle.said.notes == []
    del handle.fake.fail["start"]
    made = preview(handle, req)
    assert made["blocked"] is None and made["today"]["n"] == 0
    assert confirm(handle, req, made)["status"] == "sent"


@pytest.mark.parametrize(
    "error", [Refused("host_down", "slow", status="timeout"), TimeoutError("no answer")]
)
def test_an_unclear_start_is_never_repeated_by_itself(handle, error) -> None:
    turn = handle.said.add()
    req = Request(turn["id"])
    handle.fake.fail["start"] = error
    result = confirm(handle, req)
    assert result["status"] == "unclear" and result["today"]["n"] == 1
    del handle.fake.fail["start"]
    handle.fake.calls.clear()
    assert "look at the agents list" in preview(handle, req)["blocked"]
    with pytest.raises(Refused):
        confirm(handle, req)
    assert handle.fake.calls == []
    anew = dataclasses.replace(req, anew=True)
    made = preview(handle, anew)
    assert made["blocked"] is None
    assert confirm(handle, anew, made)["status"] == "sent"
    assert handle.ledger.today(5)["n"] == 2


def test_what_did_not_arrive_is_sent_again_to_the_same_agent(handle) -> None:
    turn = handle.said.add()
    req = Request(turn["id"])
    handle.fake.fail["upload"] = Refused("host_down", "gone", status="unreachable")
    result = confirm(handle, req)
    assert result["status"] == "started" and result["error"] == "host_down"
    assert "use Send again" in preview(handle, req)["blocked"]

    del handle.fake.fail["upload"]
    handle.fake.fail["act"] = Refused("busy", "busy")
    again = dataclasses.replace(req, again=True)
    made = preview(handle, again)
    assert made["id"] == result["id"] and made["target"]["upload"] is True
    assert confirm(handle, again, made)["status"] == "started"

    del handle.fake.fail["act"]
    handle.fake.calls.clear()
    made = preview(handle, again)
    assert made["target"]["upload"] is False and "<batch>" not in made["prompt"]
    assert confirm(handle, again, made)["status"] == "sent"
    assert handle.fake.steps() == ["act"]  # no second agent, no second copy of the files
    assert handle.ledger.today(5)["n"] == 1
    with pytest.raises(Refused, match="nothing to send again"):
        preview(handle, again)


def test_an_agent_that_is_not_ready_gets_the_files_but_no_message(handle) -> None:
    turn = handle.said.add()
    handle.fake.ready = False
    result = confirm(handle, Request(turn["id"]))
    assert result["status"] == "started" and result["error"] == "not_ready"
    assert handle.fake.steps() == ["start", "upload", "upload"]


def test_a_step_the_process_did_not_finish(handle) -> None:
    turn = handle.said.add()
    base = {"turn": turn["id"], "at": "2030-03-17T17:00:00+00:00", "mode": "new", "turns": 1}
    handle.ledger.add({**base, "id": "ce-300317-170000-aaaa", "status": "starting"})
    handle.ledger.add({**base, "id": "ce-300317-170000-bbbb", "status": "sending", "maybe": True})
    starting, sending = handle.ledger.entries()
    assert starting["status"] == "unclear"
    assert (sending["status"], sending["error"]) == ("started", "interrupted")
    assert starting["error"] == "interrupted" and not starting.get("maybe")
    with handle.ledger.one_at_a_time():  # the next confirm keeps it: the lock is its own now
        assert [e["status"] for e in handle.ledger.entries()] == ["unclear", "started"]
        handle.ledger.patch("ce-300317-170000-bbbb", status="sending")
        assert handle.ledger.entries()[1]["status"] == "sending"  # under way, not lost


def _started(handle, **kw):
    """An agent this plugin started earlier, idle in the checkout."""
    turn = handle.said.add()
    confirm(handle, Request(turn["id"]))
    agent = handle.fake.cards[0]
    for name, value in kw.items():
        setattr(agent, name, value)
    handle.fake.calls.clear()
    return agent


def test_reuse_of_an_idle_agent_this_plugin_started(handle) -> None:
    agent = _started(handle)
    other = card("claude-700007", str(handle.repo))  # in the checkout, started by someone else
    handle.fake.cards.append(other)
    turn = handle.said.add()
    made = preview(handle, Request(turn["id"]))
    assert [a["ref"] for a in made["agents"]] == [agent.ref]
    assert (
        "that agent is no longer idle"
        in preview(handle, Request(turn["id"], agent=other.ref))["blocked"]
    )

    req = Request(turn["id"], agent=agent.ref)
    made = preview(handle, req)
    assert made["target"]["mode"] == "reuse" and made["dir"].startswith(str(handle.repo))
    with pytest.raises(Refused, match="stale"):
        confirm(handle, req, made, expect_since="2030-01-01T00:00:00+00:00")
    assert handle.fake.calls == []
    assert confirm(handle, req, made)["status"] == "sent"
    assert handle.fake.steps() == ["upload", "upload", "act"]
    assert handle.fake.sent()[0]["expect_since"] == agent.state_since
    assert "force" not in handle.fake.sent()[0]


@pytest.mark.parametrize(
    "gone",
    [
        {"state": "working"},
        {"state": "dead"},
        {"question": object()},
        {"host_stale": True},
        {"sub": True},
        {"cwd": "/somewhere/else"},
    ],
    ids=["working", "dead", "asking", "stale-host", "subagent", "moved"],
)
def test_an_agent_that_cannot_take_a_message_is_not_offered(handle, gone) -> None:
    _started(handle, **gone)
    assert preview(handle, Request(handle.said.add()["id"]))["agents"] == []


def test_the_latest_agents_are_offered_first_and_at_most_eight(handle) -> None:
    conf = Conf(repos=(Repo(0, "", str(handle.repo)),))
    cards, started = {}, []
    for i in range(10):
        key = f"claude-{i:06d}"
        cards[f"box1/{key}"] = card(
            key, str(handle.repo), last_event_at=f"2030-03-17T17:{i:02d}:00+00:00", title="t" * 80
        )
        where = {"host": "", "path": str(handle.repo)}
        started.append({"ref": f"box1/{key}", "repo": where, "cwd": str(handle.repo)})
    rows = ccrepos.reuse_candidates(None, cards, started, conf)[:8]
    assert [r["ref"] for r in rows] == [f"box1/claude-{i:06d}" for i in range(9, 1, -1)]
    assert len(rows[0]["task"]) == 50


def test_an_agent_in_a_worktree_of_the_checkout_is_still_there(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(ccsteps.ccrepos.inventory, "own", lambda: "box1")
    repo, tree = tmp_path / "demo-project", tmp_path / "demo-project-wt"
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}

    def git(*args: str) -> None:
        subprocess.run(["git", *args], check=True, capture_output=True, env=env)

    git("init", "-q", str(repo))
    who = ["-c", "user.name=alice", "-c", "user.email=alice@example.com"]
    git("-C", str(repo), *who, "commit", "-q", "--allow-empty", "-m", "start")
    git("-C", str(repo), "worktree", "add", "-q", str(tree))
    real = str(repo.resolve())
    (tree / "src").mkdir()
    assert ccrepos.still_there(str(tree.resolve() / "src"), "", real, {})
    assert not ccrepos.still_there(str(tmp_path / "demo-project-other"), "", real, {})
    assert ccrepos.worktrees("", str(tmp_path)) == ()
