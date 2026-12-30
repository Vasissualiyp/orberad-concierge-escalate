"""A server that is killed while the message is on its way, on this machine: what is known about it
is said before a person sends it again."""

from __future__ import annotations

import pytest

from concierge_tree import needs_concierge
from realserver import Real, until

pytestmark = needs_concierge
MAYBE = "The message may have arrived already"


@pytest.fixture
def real(tmp_path, isolated, real_tmux_bin):
    server = Real(tmp_path)
    server.start()
    try:
        yield server
        assert "Traceback" not in server.server.stderr, server.server.stderr
    finally:
        server.stop()


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_killed_server_leaves_a_warning_and_send_again(real, tmp_path, when) -> None:
    turn = real.ask("draw a logo for demo-project")
    shown = real.killed_in_a_send(turn["id"], when, tmp_path / "hangs")
    entry = real.said_of(turn["id"])["entry"]
    assert (entry["status"], entry["error"], entry["maybe"]) == ("started", "interrupted", True)
    ref = entry["ref"]
    real.idle(ref)
    assert (shown["id"] in real.said(ref)) is (when == "after")
    assert "use Send again" in real.preview(turn["id"])["blocked"]

    made = real.preview(turn["id"], again=True)
    assert MAYBE in made["warnings"][0] and made["blocked"] is None
    assert made["target"]["upload"] is False and made["today"]["n"] == 1
    done = real.confirm(turn["id"], made)
    assert (done["status"], done["ref"]) == ("sent", ref)
    until(lambda: made["prompt"] in real.said(ref))
    assert list(real.cards()) == [ref]
