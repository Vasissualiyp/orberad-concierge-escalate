"""The web routes: an owner's signed-in device only. The confirm needs a person's click or key."""

from __future__ import annotations

import re
from typing import Any

from agentctl_core.kernel.contrib import Policy
from agentctl_core.kernel.errors import NotFound, Refused

from . import app, ccescalate, ccsteps
from .reasons import reasons

BASE = "/api/x/concierge-escalate"
STATE_TURNS = 60
_REF_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,120}")
_ASKED = ("turn", "turns", "repo", "choice", "agent", "note", "again", "anew", "via")
_CONFIRM = ("id", "digest", "expect_since", "confirm")


def _bad(text: str) -> Refused:
    return Refused("bad_request", text)


def _body(req: Any, allowed: tuple[str, ...]) -> dict[str, Any]:
    body = req.json
    if not isinstance(body, dict):
        raise _bad("the body is a JSON object")
    unknown = sorted(set(body) - set(allowed))
    if unknown:
        raise _bad(f"unexpected fields: {', '.join(unknown)}")
    return body


def _number(body: dict, name: str, default: int | None, low: int, high: int) -> int | None:
    value = body.get(name)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise _bad(f"bad {name}")
    return value


def parse(body: dict[str, Any]) -> ccescalate.Request:
    turn, agent, note = body.get("turn"), body.get("agent"), body.get("note", "")
    if not isinstance(turn, str) or not ccescalate.TURN_RE.fullmatch(turn):
        raise _bad("bad turn")
    if agent is not None and (not isinstance(agent, str) or not _REF_RE.fullmatch(agent)):
        raise _bad("bad agent")
    if not isinstance(note, str) or len(note) > 4000:
        raise _bad("bad note")
    flags = {}
    for name in ("again", "anew"):
        flags[name] = body.get(name, False)
        if not isinstance(flags[name], bool):
            raise _bad(f"bad {name}")
    return ccescalate.Request(
        turn,
        _number(body, "turns", ccescalate.TURNS_DEFAULT, 1, ccescalate.TURNS_MAX),
        _number(body, "repo", None, 0, 100),
        _number(body, "choice", None, 0, 100),
        agent,
        note,
        **flags,
    )


def state(req: Any) -> dict[str, Any]:
    """What the buttons under the turns show: the signs of failure and what was already sent."""
    ccsteps.owner_device(req.actor)
    handle = app.get()
    conf = handle.conf()
    ids = [t for t in (req.arg("turns") or "").split(",") if t]
    if len(ids) > STATE_TURNS or not all(ccescalate.TURN_RE.fullmatch(t) for t in ids):
        raise _bad("bad turns")
    if not conf.repos:
        return {"on": False, "turns": {}}
    threads, found = handle.threads(), {}
    for ident in ids:
        try:
            (turn,) = threads.turns(upto=ident, n=1)
        except NotFound:
            continue
        entry = handle.ledger.for_turn(ident)
        found[ident] = {
            "reasons": reasons(turn, conf.models_on),
            "entry": ccescalate.public_entry(entry) if entry else None,
        }
    return {"on": True, "turns": found, "today": handle.ledger.today(conf.per_day)}


def preview(req: Any) -> dict[str, Any]:
    ccsteps.owner_device(req.actor)
    body = _body(req, _ASKED)
    return ccescalate.build(app.get(), parse(body)).preview


def confirm(req: Any) -> dict[str, Any]:
    ccsteps.owner_device(req.actor)
    body = _body(req, (*_ASKED, *_CONFIRM))
    if body.get("confirm") is not True:
        raise Refused("confirm_required", "confirm it")
    eid, digest, since = body.get("id"), body.get("digest"), body.get("expect_since")
    if not isinstance(eid, str) or not isinstance(digest, str):
        raise _bad("id and digest of the dry run are required")
    if since is not None and not isinstance(since, str):
        raise _bad("bad expect_since")
    return ccsteps.run(
        app.get(), parse(body), req.actor, eid=eid, digest=digest, expect_since=since
    )


_HERE = f"{__package__}.routes"
# (method, path, target, policy): the contributor makes routes of them
ROUTES: tuple[tuple[str, str, str, Policy], ...] = (
    ("GET", f"{BASE}/state", f"{_HERE}:state", Policy(role="owner")),
    (
        "POST",
        f"{BASE}/preview",
        f"{_HERE}:preview",
        Policy(role="owner", rate="concierge-escalate", max_body=32768),
    ),
    (
        "POST",
        f"{BASE}/confirm",
        f"{_HERE}:confirm",
        Policy(
            role="owner",
            human=True,
            rate="concierge-escalate-confirm",
            audit="concierge-escalate.confirm",
            audit_text=False,
            max_body=32768,
        ),
    ),
)
