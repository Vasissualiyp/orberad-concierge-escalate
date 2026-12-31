"""The routes over HTTP: who may call them and what a body may hold."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from orberad.kernel.contrib import RateCategory, Route
from orberad.kernel.lazy import lazy
from orberad.model.types import Actor
from orberad.testing.web import InProcessServer

from fakes import Handle, Refused, card
from orberad_concierge_escalate import app, ccsteps, routes

BASE = routes.BASE


class _Routes:
    """The plugin's routes and rates alone; the handle is the test's."""

    id = owner = "concierge-escalate"
    requires = ()

    def register(self, api) -> None:
        for method, path, target, policy in routes.ROUTES:
            api.points.contribute("core.routes", Route(method, path, lazy(target), policy))
        api.points.contribute("core.rate_limits", RateCategory("concierge-escalate", 30))
        api.points.contribute("core.rate_limits", RateCategory("concierge-escalate-confirm", 2))


@pytest.fixture
def made(tmp_path):
    handle = Handle(tmp_path)
    server = InProcessServer([_Routes()])
    app.set_app(handle)
    try:
        yield server, handle
    finally:
        app.set_app(None)
        server.stop()


def post(session, path, body, *, via="click"):
    headers = {"x-orberad-via": via} if via else {}
    return session.post(f"{BASE}/{path}", body, headers)


def confirm_body(preview, turn):
    return {
        "turn": turn["id"],
        "id": preview["id"],
        "digest": preview["digest"],
        "confirm": True,
    }


def test_a_viewer_gets_nothing(made) -> None:
    server, handle = made
    turn = handle.said.add()
    viewer = server.session(role="viewer")
    assert viewer.get(f"{BASE}/state?turns={turn['id']}").status == 403
    assert post(viewer, "preview", {"turn": turn["id"]}).status == 403
    assert post(viewer, "confirm", {"turn": turn["id"]}).status == 403
    assert handle.fake.calls == []


def test_a_viewer_and_an_agent_cannot_choose_an_agent(made, monkeypatch) -> None:
    server, handle = made
    turn = handle.said.add()
    monkeypatch.setattr(ccsteps.ccrepos.inventory, "own", lambda: "box1")
    agent = card("claude-500005", str(handle.repo), started_by="person")
    handle.fake.cards.append(agent)
    body = {"turn": turn["id"], "agent": agent.ref}
    shown = post(server.session(), "preview", body).json()
    assert shown["target"]["ref"] == agent.ref
    pressed = {**confirm_body(shown, turn), "agent": agent.ref}
    pressed["expect_since"] = shown["target"]["state_since"]
    viewer = server.session(role="viewer")
    assert post(viewer, "preview", body).status == 403
    assert post(viewer, "confirm", pressed).status == 403
    for actor in (Actor("web", agent="fake-000000000001", device="d" * 32), Actor("mcp")):
        with pytest.raises(Refused):
            routes.confirm(SimpleNamespace(actor=actor, json=pressed))
    foreign = {"x-orberad-via": "click", "origin": "https://example.com"}
    assert server.session().post(f"{BASE}/confirm", pressed, foreign).status == 403
    assert handle.fake.calls == []


def test_the_confirm_needs_a_click_a_confirm_and_the_dry_run(made) -> None:
    server, handle = made
    turn = handle.said.add()
    owner = server.session()
    preview = post(owner, "preview", {"turn": turn["id"]}).json()
    body = confirm_body(preview, turn)
    assert post(owner, "confirm", body, via=None).status == 403
    assert post(owner, "confirm", {**body, "confirm": "yes"}).status == 400
    done = post(owner, "confirm", body)
    assert done.status == 200 and done.json()["status"] == "sent", done.body
    assert post(owner, "confirm", body).status == 429  # two a minute
    assert handle.fake.steps().count("start") == 1


def test_state_and_bodies(made) -> None:
    server, handle = made
    turn = handle.said.add(state="failed", answer="", error="timeout")
    owner = server.session()
    found = owner.get(f"{BASE}/state?turns={turn['id']},ct-ffffffffff").json()
    assert found["on"] is True and list(found["turns"]) == [turn["id"]]
    assert found["turns"][turn["id"]] == {"reasons": ["failed"], "entry": None}
    assert owner.get(f"{BASE}/state?turns=../x").status == 400
    assert post(owner, "preview", {"turn": "nope"}).status == 400
    for extra in (
        {"cwd": "/elsewhere"},
        {"host": "box9"},
        {"turns": "6"},
        {"turns": True},
        {"turns": 13},
        {"agent": "no-slash"},
        {"again": "yes"},
        {"repo": -1},
    ):
        assert post(owner, "preview", {"turn": turn["id"], **extra}).status == 400, extra
    handle.config["plugins.concierge-escalate.repos"] = []
    assert owner.get(f"{BASE}/state?turns={turn['id']}").json() == {"on": False, "turns": {}}
    assert post(owner, "preview", {"turn": turn["id"]}).status == 404
