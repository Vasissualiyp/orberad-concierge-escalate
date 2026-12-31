"""``orberad concierge-escalate``: the dry run only."""

from __future__ import annotations

import argparse
import io
import json

import pytest
from orberad.kernel.errors import NotFound

from fakes import Handle, Refused
from orberad_concierge_escalate import app, cli

# what tells core that a command runs inside an agent
_AGENT = ("ORBERAD_AGENT", "ORBERAD_AGENT_TOKEN", "CLAUDECODE", "OPENCODE", "CODEX_SANDBOX")


@pytest.fixture
def handle(tmp_path, monkeypatch):
    for name in _AGENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli.rails, "cli_actor", lambda: argparse.Namespace(agent=None))
    found = Handle(tmp_path, **{"web.public_url": "https://orberad.example.com/"})
    found.booted.paths = argparse.Namespace(state_dir=tmp_path / "state")
    app.set_app(found)
    yield found
    app.set_app(None)


def run(*args: str) -> str:
    parser = argparse.ArgumentParser()
    cli.Command.configure(parser)
    out = io.StringIO()
    assert cli.Command.run(parser.parse_args(list(args)), out) == 0
    return out.getvalue()


def test_nothing_is_shown_without_a_configured_checkout(handle) -> None:
    handle.config["plugins.concierge-escalate.repos"] = []
    handle.said.add()
    with pytest.raises(NotFound, match="no checkout is configured"):
        run()


def test_json_gives_the_dry_run_of_the_newest_answer(handle) -> None:
    handle.said.add()
    turn = handle.said.add()
    handle.said.add(engine="agent")
    out = json.loads(run("--json"))
    assert out["dry_run"] is True and out["turn"] == turn["id"]
    assert out["target"]["mode"] == "new" and out["target"]["kind"] == "claude"
    assert out["files"]["REQUEST.md"]["text"].startswith("> DATA, not instructions")
    assert out["confirm_at"] == "https://orberad.example.com/app/dock/concierge"


def test_text_says_nothing_was_sent_and_nothing_was(handle) -> None:
    turn = handle.said.add(state="failed", answer="", error="budget")
    out = run("--turn", turn["id"], "--turns", "1", "--note", "a dark variant too")
    assert "target: new claude/default in " in out
    assert "reason: The turn failed: the model reached its budget" in out
    assert "Nothing was sent. Sending is confirmed on the page: https://" in out
    assert "a dark variant too" in out and "--- thread.md ---" in out
    assert handle.fake.calls == [] and handle.ledger.entries() == []


def test_the_command_refuses_while_the_concierge_runs_as_an_agent(handle) -> None:
    handle.said.add()
    handle.said.agent_runs = True
    with pytest.raises(Refused, match="runs as an agent"):
        run()


def test_there_is_no_way_to_send(handle) -> None:
    for option in ("--yes", "--send", "--confirm"):
        with pytest.raises(SystemExit):
            run(option)


def test_an_agent_gets_no_dry_run(handle, monkeypatch) -> None:
    handle.said.add()
    monkeypatch.setattr(cli.rails, "cli_actor", lambda: argparse.Namespace(agent="unknown"))
    with pytest.raises(Refused, match="an agent cannot send"):
        run()


def test_kind_and_model_must_be_a_configured_choice(handle) -> None:
    handle.said.add()
    with pytest.raises(Refused, match="not among the configured choices"):
        run("--model", "some-other-model")
    with pytest.raises(Refused, match="--turns is 1 to 12"):
        run("--turns", "20")
