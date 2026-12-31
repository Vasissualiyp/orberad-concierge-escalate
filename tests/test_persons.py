"""The agents that a person started: offered for the message only while they are idle, on this
machine and, links followed, inside a configured checkout."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from fakes import Handle, Refused, card
from orberad_concierge_escalate import ccescalate, ccsteps
from test_ccescalate import confirm, preview

Request = ccescalate.Request
GONE = "that agent is no longer idle"


@pytest.fixture
def handle(tmp_path, monkeypatch) -> Handle:
    monkeypatch.setattr(ccsteps, "READY_S", 0.3)
    monkeypatch.setattr(ccsteps.ccrepos.inventory, "own", lambda: "box1")
    return Handle(tmp_path)


def person(handle, cwd: Path | str | None = None, key: str = "claude-500005", **kw):
    """An agent that a person started, in the checkout unless `cwd` says else."""
    agent = card(key, str(cwd if cwd is not None else handle.repo), started_by="person", **kw)
    handle.fake.cards.append(agent)
    return agent


def offered(handle) -> list[str]:
    return [a["ref"] for a in preview(handle, Request(handle.said.add()["id"]))["agents"]]


def refused(handle, ref: str) -> None:
    """Not listed, and not taken by its id either."""
    turn = handle.said.add()
    made = preview(handle, Request(turn["id"], agent=ref))
    assert made["agents"] == [] and GONE in made["blocked"]
    with pytest.raises(Refused, match=GONE):
        confirm(handle, Request(turn["id"], agent=ref), made)
    assert handle.fake.calls == []


def test_an_agent_a_person_started_is_offered_and_gets_the_message(handle) -> None:
    (handle.repo / "docs").mkdir()
    agent = person(handle, handle.repo / "docs", title="tidy the docs")
    turn = handle.said.add()
    made = preview(handle, Request(turn["id"]))
    (row,) = made["agents"]
    assert (row["ref"], row["by"], row["place"]) == (agent.ref, "person", agent.cwd)
    assert made["target"]["mode"] == "new"  # the program never picks an agent

    req = Request(turn["id"], agent=agent.ref)
    made = preview(handle, req)
    assert made["target"]["mode"] == "reuse" and made["target"]["sid"] == agent.sid
    assert made["target"]["cwd"] == agent.cwd
    assert made["dir"] == f"{agent.cwd}/.orberad/uploads/<batch>/"
    assert "that a person had started" in made["files"]["REQUEST.md"]["text"]
    assert handle.fake.calls == []
    assert confirm(handle, req, made)["status"] == "sent"
    assert handle.fake.steps() == ["upload", "upload", "act"]


@pytest.mark.parametrize("who", ["agent", "unknown", "cli", "plugin:planner", ""])
def test_only_a_person_start_counts(handle, who) -> None:
    agent = person(handle)
    agent.started_by = who
    refused(handle, agent.ref)


def test_a_card_that_says_person_over_a_record_that_does_not(handle) -> None:
    agent = person(handle)
    answer = handle.fake.agent

    def forged(ref):
        view = answer(ref)
        view.record["started_by"] = "agent"
        return view

    handle.fake.agent = forged
    refused(handle, agent.ref)


@pytest.mark.parametrize(
    "gone",
    [
        {"state": "working"},
        {"state": "dead"},
        {"state": "waiting_input"},
        {"question": object()},
        {"host_stale": True},
        {"sub": True},
    ],
    ids=["working", "dead", "waiting", "asking", "stale-host", "subagent"],
)
def test_a_persons_agent_that_is_not_free_is_not_offered(handle, gone) -> None:
    refused(handle, person(handle, **gone).ref)


def test_a_persons_agent_on_another_machine_is_not_offered(handle) -> None:
    far = person(handle, host="box2", ref="box2/claude-500005")
    refused(handle, far.ref)


def test_a_card_of_another_machine_that_claims_to_be_this_one(handle) -> None:
    far = person(handle, ref="box2/claude-500005")
    refused(handle, far.ref)


def test_a_directory_outside_the_checkout_does_not_count(handle, tmp_path) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (handle.repo / "way-out").symlink_to(outside)
    (handle.repo / "docs").mkdir()
    for number, cwd in enumerate(
        [
            outside,
            handle.repo / "way-out",  # a link out of the checkout
            handle.repo / "docs" / ".." / ".." / "elsewhere",
            f"{handle.repo}-other",
            handle.repo / "not-there",
            "demo-project",  # not absolute
        ]
    ):
        refused(handle, person(handle, cwd, key=f"claude-60000{number}").ref)


def test_a_link_into_the_checkout_and_a_linked_checkout_count(handle, tmp_path) -> None:
    (tmp_path / "way-in").symlink_to(handle.repo)
    agent = person(handle, tmp_path / "way-in")
    assert offered(handle) == [agent.ref]
    agent.cwd = str(handle.repo)
    handle.config["plugins.concierge-escalate.repos"] = [{"path": str(tmp_path / "way-in")}]
    assert offered(handle) == [agent.ref]


def git(home: Path, *args: str) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(home)}
    subprocess.run(["git", *args], check=True, capture_output=True, env=env)


def commit(home: Path, repo: Path) -> None:
    git(home, "init", "-q", str(repo))
    who = ["-c", "user.name=alice", "-c", "user.email=alice@example.com"]
    git(home, "-C", str(repo), *who, "commit", "-q", "--allow-empty", "-m", "start")


def test_a_worktree_counts_only_when_it_points_back(handle, tmp_path) -> None:
    commit(tmp_path, handle.repo)
    tree, other = tmp_path / "demo-project-wt", tmp_path / "other-project"
    git(tmp_path, "-C", str(handle.repo), "worktree", "add", "-q", str(tree))
    commit(tmp_path, other)
    agent = person(handle, tree)
    assert offered(handle) == [agent.ref]
    # git lists what its own files name: one of them now names another repository
    (listed,) = (handle.repo / ".git" / "worktrees").iterdir()
    (listed / "gitdir").write_text(f"{other}/.git\n", encoding="utf-8")
    agent.cwd = str(other)
    refused(handle, agent.ref)


def test_a_checkout_inside_a_repository_does_not_stand_for_all_of_it(handle, tmp_path) -> None:
    commit(tmp_path, handle.repo)
    part, tree = handle.repo / "part", tmp_path / "demo-project-wt"
    part.mkdir()
    git(tmp_path, "-C", str(handle.repo), "worktree", "add", "-q", str(tree))
    handle.config["plugins.concierge-escalate.repos"] = [{"path": str(part)}]
    refused(handle, person(handle, tree).ref)
    refused(handle, person(handle, handle.repo, key="claude-700007").ref)


def test_a_checkout_that_is_a_worktree_does_not_take_in_the_main_one(handle, tmp_path) -> None:
    main = tmp_path / "main-project"
    commit(tmp_path, main)
    handle.repo.rmdir()
    git(tmp_path, "-C", str(main), "worktree", "add", "-q", str(handle.repo))
    refused(handle, person(handle, main).ref)


@pytest.mark.parametrize(
    "change",
    [
        {"state": "working"},
        {"question": object()},
        {"cwd": "/somewhere/else"},
        {"started_by": "agent"},
        {"state_since": "2030-03-17T17:45:00+00:00"},
    ],
    ids=["working", "asking", "moved", "not-a-person", "was-busy"],
)
def test_a_change_between_the_dry_run_and_the_start_is_refused(handle, change) -> None:
    agent = person(handle)
    req = Request(handle.said.add()["id"], agent=agent.ref)
    made = preview(handle, req)
    for name, value in change.items():
        setattr(agent, name, value)
    with pytest.raises(Refused):
        confirm(handle, req, made)
    assert handle.fake.calls == [] and handle.ledger.entries() == []


def test_a_directory_that_became_a_link_out_after_the_dry_run(handle, tmp_path) -> None:
    (handle.repo / "docs").mkdir()
    agent = person(handle, handle.repo / "docs")
    req = Request(handle.said.add()["id"], agent=agent.ref)
    made = preview(handle, req)
    (handle.repo / "docs").rmdir()
    (tmp_path / "elsewhere").mkdir()
    (handle.repo / "docs").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(Refused, match=GONE):
        confirm(handle, req, made)
    assert handle.fake.calls == []


def test_send_again_to_a_persons_agent_checks_it_again(handle, tmp_path) -> None:
    agent = person(handle)
    turn = handle.said.add()
    handle.fake.fail["act"] = Refused("busy", "the agent is busy")
    assert confirm(handle, Request(turn["id"], agent=agent.ref))["status"] == "started"
    handle.fake.fail.clear()
    handle.fake.calls.clear()
    again = Request(turn["id"], again=True)
    assert preview(handle, again)["blocked"] is None
    assert "that a person had started" in preview(handle, again)["files"]["REQUEST.md"]["text"]
    (tmp_path / "elsewhere").mkdir()
    agent.cwd = str(tmp_path / "elsewhere")
    made = preview(handle, again)
    assert GONE in made["blocked"]
    with pytest.raises(Refused, match=GONE):
        confirm(handle, again, made)
    assert handle.fake.calls == []


def test_nothing_is_shown_or_sent_while_the_concierge_runs_as_an_agent(handle) -> None:
    agent = person(handle)
    req = Request(handle.said.add()["id"], agent=agent.ref)
    made = preview(handle, req)
    handle.said.agent_runs = True
    with pytest.raises(Refused, match="runs as an agent"):
        preview(handle, req)
    with pytest.raises(Refused, match="runs as an agent"):
        confirm(handle, req, made)
    assert handle.fake.calls == [] and handle.ledger.entries() == []
