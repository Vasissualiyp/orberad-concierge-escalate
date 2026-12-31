"""The confirm: start an agent (or take the chosen one), give it the two files, send the message.

Each step's outcome is stored before the next begins. Nothing is retried by itself: what did not
arrive waits for a person's "Send again", and a start whose outcome is unknown is never repeated.
"""

from __future__ import annotations

import time
from typing import Any

from orberad.hosts import route
from orberad.kernel import log
from orberad.kernel.clock import iso
from orberad.kernel.errors import NotFound, OrberadError, RateLimited, Refused
from orberad.model.types import Actor, StartSpec

from . import ccrender, ccrepos
from .ccescalate import Plan, Request, build, public_entry

READY_S = 20.0  # how long a new agent may take to be able to read a message
READY_STEP_S = 0.25
# a machine that said one of these did nothing; any other silence leaves the start unclear
CLEAN_HOST = ("off", "config", "missing", "version", "unpolled")
STALE_TEXT = "stale: the conversation or the agent changed, review it again"
_log = log.get("concierge-escalate")


def owner_device(actor: Actor) -> None:
    """Only an owner's device that core authenticated on the web. An actor says "owner" by default,
    so its role alone proves nothing."""
    if actor.agent is not None:
        raise Refused("inside_agent", "an agent cannot do this")
    if actor.surface != "web" or not actor.device or actor.role != "owner":
        raise Refused("human_only", "this needs a signed-in device of the owner")


def person(actor: Actor) -> None:
    """A person at such a device, by a click or a key."""
    owner_device(actor)
    if not actor.human or actor.via not in ("click", "key"):
        raise Refused("human_only", "this needs a person's click or key")


def _unclear(error: Exception) -> bool:
    if not isinstance(error, OrberadError):
        return True
    if isinstance(error, Refused) and error.code == "host_down":
        return error.extra.get("status") not in CLEAN_HOST
    return False


def _refused(error: Exception) -> bool:
    """Whether a send surely did not happen; after any other failure the message may be there."""
    return isinstance(error, (Refused, NotFound)) and not _unclear(error)


def _code(error: Exception) -> str:
    return getattr(error, "code", None) or "error"


def run(
    handle: Any, req: Request, actor: Actor, *, eid: str, digest: str, expect_since: str | None
) -> dict[str, Any]:
    """Bound to the dry run's id and digest, and to the chosen agent's ``state_since``."""
    person(actor)
    if not ccrender.ID_RE.fullmatch(eid):
        raise Refused("bad_request", "bad escalation id")
    ledger = handle.ledger
    with ledger.one_at_a_time():
        entry = ledger.for_turn(req.turn)
        resumed = req.again and entry is not None and entry["id"] == eid
        if not resumed and ledger.used(eid):
            raise Refused("stale", STALE_TEXT)
        if not req.again:
            today = ledger.today(handle.conf().per_day)
            if today["n"] >= today["cap"]:
                error = RateLimited(ledger.seconds_left_today())
                error.args = (f"escalation limit reached for today ({today['cap']})",)
                raise error
        plan = build(handle, req, eid)
        if plan.preview["blocked"]:
            raise Refused("busy", plan.preview["blocked"])
        since = plan.target.get("state_since")
        if digest != plan.preview["digest"] or (since and expect_since != since):
            raise Refused("stale", STALE_TEXT)
        backend = handle.backend()
        if plan.target["mode"] == "again":
            entry = ledger.patch(eid, status="sending", error=None, tries=entry.get("tries", 1) + 1)
        else:
            entry = _record(handle, req, plan, actor, eid)
        handle.changed(req.turn)
        try:
            if plan.target["mode"] == "new":
                entry = _start(handle, backend, plan, entry, actor)
            if entry["status"] == "sending":
                entry = _deliver(handle, backend, plan, entry, actor)
        finally:
            _publish(handle, req.turn, eid)
    return {"id": eid, **public_entry(entry), "today": ledger.today(handle.conf().per_day)}


def _record(handle: Any, req: Request, plan: Plan, actor: Actor, eid: str) -> dict[str, Any]:
    """Written before anything happens, so that a process that dies leaves it behind."""
    target = plan.target
    new = target["mode"] == "new"
    repo = next(r for r in handle.conf().repos if r.id == target["repo"])
    entry = {
        "id": eid,
        "turn": req.turn,
        "at": iso(handle.api.clock.now()),
        "mode": target["mode"],
        "status": "starting" if new else "sending",
        "tries": 1,
        "maybe": False,
        "repo": {"host": repo.host, "path": repo.path},
        "ref": None if new else target["ref"],
        "sid": None if new else target["sid"],
        "cwd": None if new else target["cwd"],
        "kind": target["kind"],
        "model": target["model"],
        "by": target.get("by"),
        "turns": plan.preview["stats"]["turns"],
        "bytes": plan.preview["stats"]["bytes"],
        "via": actor.via,
        "device": actor.device[:16],
        "error": None,
    }
    handle.ledger.add(entry)
    return entry


def _start(handle: Any, backend: Any, plan: Plan, entry: dict, actor: Actor) -> dict[str, Any]:
    target = plan.target
    spec = StartSpec(
        target["kind"],
        target["path"],
        actor,
        host=None if ccrepos.is_local(target["host"]) else target["host"],
        model=target["model"] or None,
        refs={"concierge_escalate": entry["id"]},  # a label for people; nothing reads it back
    )
    try:
        card = backend.start(spec)
    except Exception as error:
        unclear = _unclear(error)
        status = "unclear" if unclear else "failed"
        entry = handle.ledger.patch(entry["id"], status=status, error=_code(error))
        if not unclear:
            raise
        _log.warning("the outcome of a start is unclear: %s", error)
        return entry
    return handle.ledger.patch(
        entry["id"], status="sending", ref=card.ref, sid=card.sid, cwd=card.cwd
    )


def _current(backend: Any, ref: str) -> tuple[str, str, bool]:
    """(state, state_since, whether its program has started) of an agent, asked now."""
    host = ref.partition("/")[0]
    if ccrepos.is_local(host):
        view = backend.agent(ref)
        return view.card.state, view.card.state_since, bool(view.record.get("session_id"))
    record = route.get(ref, max_age=1.0)
    return record.state, record.state_since, bool(record.session_id)


def _ready(backend: Any, ref: str) -> str:
    """Wait until a new agent's program reads its terminal; returns its state_since."""
    deadline = time.monotonic() + READY_S
    while True:
        state, since, started = _current(backend, ref)
        if state == "dead":
            raise Refused("dead", "the agent ended")
        if started and state in ccrepos.REUSE_STATES:
            return since
        if time.monotonic() >= deadline:
            raise Refused("busy", "not_ready")
        time.sleep(READY_STEP_S)


def _upload(handle: Any, backend: Any, plan: Plan, entry: dict, actor: Actor) -> dict[str, Any]:
    batch, rels = None, []
    for name in ccrender.NAMES:
        data = plan.files[name].encode()
        done = backend.upload(entry["ref"], name, iter([data]), len(data), batch, actor)
        batch = done.dir
        rels.append({"name": name, "rel": done.rel, "bytes": done.bytes})
    hashes = {name: ccrender.sha(text) for name, text in plan.files.items()}
    return handle.ledger.patch(entry["id"], rels=rels, files=hashes)


def _deliver(handle: Any, backend: Any, plan: Plan, entry: dict, actor: Actor) -> dict[str, Any]:
    """The files, then the message; what fails leaves the entry at "started"."""
    ledger, eid = handle.ledger, entry["id"]
    try:
        if plan.target["mode"] != "again" or plan.target["upload"]:
            entry = _upload(handle, backend, plan, entry, actor)
        since = plan.target.get("state_since") or _ready(backend, entry["ref"])
        attachments = [
            {"rel": r["rel"], "mime": ccrender.MIME, "bytes": r["bytes"]} for r in entry["rels"]
        ]
        args = {"text": plan.prompt, "attachments": attachments, "expect_since": since}
        before = bool(entry.get("maybe"))
        ledger.patch(eid, maybe=True)  # until the answer says otherwise
        try:
            backend.act(entry["ref"], "send", args, actor)
        except Exception as error:
            if _refused(error):
                ledger.patch(eid, maybe=before)
            raise
    except Exception as error:
        code = "not_ready" if str(error) == "not_ready" else _code(error)
        _log.warning("nothing or not everything reached %s: %s", entry["ref"], error)
        return ledger.patch(eid, status="started", error=code)
    return ledger.patch(eid, status="sent", error=None, maybe=False)


def _publish(handle: Any, turn_id: str, eid: str) -> None:
    entry = next((e for e in handle.ledger.entries() if e["id"] == eid), None)
    if entry and entry["status"] != "failed" and entry.get("ref"):
        handle.note(turn_id, ref=entry["ref"], sid=entry["sid"], status=entry["status"])
    handle.changed(turn_id)
