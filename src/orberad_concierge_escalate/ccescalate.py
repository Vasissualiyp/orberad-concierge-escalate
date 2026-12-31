"""The dry run: what would be sent, to whom, and why it cannot. It writes nothing.

The confirm (``ccsteps.run``) builds it again and compares the digest, so what is sent is what
was shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from orberad.agents import models
from orberad.kernel.clock import parse
from orberad.kernel.errors import NotFound, OrberadError, Refused

from . import ccrender, ccrepos
from .reasons import reason_lines, reasons

TURNS_DEFAULT, TURNS_MIN, TURNS_MAX = 6, 1, 12
TURN_RE = re.compile(r"ct-[0-9a-f]{10}")
# core fills such a reference with data when a person sends a message
REF_TOKEN = re.compile(r"(?<![\w@])@[a-z][a-z0-9-]{0,39}:[A-Za-z0-9_.:/-]{1,128}")
PROMOTED = "the concierge runs as an agent: return to quick mode first"
ALREADY = {
    "sent": "already sent to {sid}",
    "started": "{sid} was started but did not get everything: use Send again on the turn",
    "unclear": "unclear whether an agent started: look at the agents list",
    "starting": "a send of this turn is under way",
    "sending": "a send of this turn is under way",
}


@dataclass(frozen=True)
class Request:
    """What a page or the command line asks for. A checkout and a choice are named by number."""

    turn: str
    turns: int = TURNS_DEFAULT
    repo: int | None = None
    choice: int | None = None
    agent: str | None = None
    note: str = ""
    again: bool = False  # finish what did not reach an agent that was started
    anew: bool = False  # the person looked: start another although the outcome is unclear


@dataclass
class Plan:
    """The dry run, and what the confirm needs of it."""

    preview: dict[str, Any]
    files: dict[str, str] = field(default_factory=dict)
    prompt: str = ""  # as it is sent: core adds the lines for the files
    target: dict[str, Any] = field(default_factory=dict)


def pick_turns(threads: Any, turn_id: str, n: int) -> list[dict[str, Any]]:
    """The <= n finished turns of the live conversation ending at turn_id, oldest first."""
    if not TURN_RE.fullmatch(turn_id):
        raise NotFound("no such turn")
    turns = threads.turns(upto=turn_id, n=max(TURNS_MIN, min(TURNS_MAX, n)))
    if turns[-1].get("engine") == "agent":
        raise Refused("bad_request", "that turn is not an answer of the concierge")
    return turns


def check_note(note: str) -> str:
    note = ccrender.tidy(note).strip()
    if len(note) > ccrender.CAP_NOTE:
        raise Refused("bad_request", f"a note is limited to {ccrender.CAP_NOTE} characters")
    if REF_TOKEN.search(note):
        raise Refused("bad_request", "a note cannot hold @name:id references")
    return note


def check_model(backend: Any, conf: Any, host: str) -> list[dict[str, Any]]:
    """The choices that may be started on `host`: the configured ones that core allows, else the
    default harness with its own default model."""
    far = None if ccrepos.is_local(host) else host
    try:
        kinds = backend.start_options(host=far).kinds
    except OrberadError:
        return []
    if not conf.choices:
        kind = next((k.id for k in kinds if k.default), kinds[0].id if kinds else "")
        return [{"id": 0, "kind": kind, "model": "", "label": "Default"}] if kind else []
    known = {k.id for k in kinds}
    out = []
    for choice in conf.choices:
        if choice.kind not in known:
            continue
        if choice.model:
            try:
                models.resolve(choice.kind, choice.model)
            except Refused:
                continue
        row = {"id": choice.id, "kind": choice.kind, "model": choice.model, "label": choice.label}
        out.append(row)
    return out


def _agent_row(row: dict, now: float) -> dict[str, Any]:
    since = parse(row["state_since"])
    return {**row, "idle_s": max(0, int(now - since)) if since else 0}


class _Draft:
    """The parts of one dry run."""

    def __init__(self, handle: Any, req: Request, eid: str | None) -> None:
        self.handle, self.req = handle, req
        self.conf = handle.conf()
        if not self.conf.repos:
            raise NotFound("no checkout is configured")
        self.backend = handle.backend()
        self.ledger = handle.ledger
        self.now = handle.api.clock.now()
        self.entry = self.ledger.for_turn(req.turn)
        self.blocked: str | None = None
        self.warnings: list[str] = []
        if req.again and (self.entry is None or self.entry["status"] != "started"):
            raise Refused("stale", "there is nothing to send again for this turn")
        if req.anew and self.entry:
            self._warn_anew()
        self.eid = self.entry["id"] if req.again else eid or ccrender.new_id(self.now)
        fleet = self.backend.fleet(all=True)
        self.cards = {c.ref: c for c in fleet.cards}
        self.repos = ccrepos.repo_rows(self.backend, self.conf)
        found = ccrepos.reuse_candidates(self.backend, self.cards, self.ledger.started(), self.conf)
        self.eligible = {row["ref"] for row in found}
        self.agents = [_agent_row(row, self.now) for row in found[: ccrepos.REUSE_MAX]]
        self.choices: list[dict] = []
        self.sent_already = True

    def _warn_anew(self) -> None:
        if self.entry["status"] == "unclear":
            self.warnings.append(
                "An agent may already have been started for this: look at the agents list first"
            )
        elif self.entry["status"] == "started":
            self.warnings.append(
                f"{self.entry.get('sid')} already got a part of this and stays as it is"
            )

    def block(self, why: str) -> None:
        self.blocked = self.blocked or why

    def admit(self) -> None:
        """One per turn, and only so many a day; both from the own record alone."""
        if self.req.again:
            return
        if self.entry:
            status = self.entry["status"]
            looked = self.req.anew and status in ("unclear", "started")
            if not looked:
                self.block(
                    ALREADY.get(status, ALREADY["sent"]).format(sid=self.entry.get("sid") or "?")
                )
        today = self.ledger.today(self.conf.per_day)
        if today["n"] >= today["cap"]:
            self.block(f"escalation limit reached for today ({today['cap']})")

    def target(self) -> dict[str, Any]:
        if self.req.again:
            return self._again()
        if self.req.agent:
            return self._reuse()
        return self._new()

    def _new(self) -> dict[str, Any]:
        row = next((r for r in self.repos if r["id"] == self.req.repo), None)
        if self.req.repo is None:
            row = next((r for r in self.repos if r["up"]), self.repos[0])
        if row is None:
            raise Refused("bad_request", "there is no such checkout")
        repo = next(r for r in self.conf.repos if r.id == row["id"])
        if row["up"]:
            why = ccrepos.missing(self.backend, repo)
            if why:
                row.update(up=False, why=why)
        if not row["up"]:
            self.block(f"{row['label']}: {row['why']}")
        self.choices = check_model(self.backend, self.conf, repo.host) if row["up"] else []
        choice = next((c for c in self.choices if c["id"] == self.req.choice), None)
        if self.req.choice is None and self.choices:
            choice = self.choices[0]
        if choice is None:
            if row["up"]:
                self.block("none of the configured choices can be started there")
            choice = {"id": None, "kind": "", "model": ""}
        return {
            "mode": "new",
            "repo": repo.id,
            "host": repo.host,
            "path": repo.path,
            "choice": choice["id"],
            "kind": choice["kind"],
            "model": choice["model"],
        }

    def _reuse(self) -> dict[str, Any]:
        row = next((a for a in self.agents if a["ref"] == self.req.agent), None)
        if row is None:
            self.block("that agent is no longer idle in the checkout")
            return {"mode": "reuse", "ref": self.req.agent}
        keys = ("ref", "sid", "host", "cwd", "kind", "model", "state", "state_since", "repo", "by")
        return {"mode": "reuse", **{k: row[k] for k in keys}}

    def _again(self) -> dict[str, Any]:
        ref = self.entry["ref"]
        card = self.cards.get(ref)
        out = {"mode": "again", "ref": ref, "sid": self.entry.get("sid")}
        if card is None or card.state == "dead":
            self.block("that agent has ended: start anew")
            return out
        if card.state not in ccrepos.REUSE_STATES or card.host_stale:
            self.block("that agent is busy or does not answer: wait until it is idle")
        elif self.entry["mode"] == "reuse" and ref not in self.eligible:
            self.block("that agent is no longer idle in the checkout")
        out.update(
            host=card.host,
            cwd=card.cwd,
            kind=card.kind,
            model=card.model or "",
            state=card.state,
            state_since=card.state_since,
        )
        return out


def _where(draft: _Draft, target: dict, rels: dict[str, str]) -> str:
    """The directory the files are in, as far as it is known before the confirm."""
    if rels:
        return next(iter(rels.values())).rsplit("/", 1)[0] + "/"
    if target["mode"] == "new":
        row = next(r for r in draft.repos if r["id"] == target["repo"])
        return row["label"].rstrip("/") + "/.orberad/uploads/<batch>/"
    cwd = target.get("cwd")
    if not cwd:
        return ""
    host = "" if ccrepos.is_local(target["host"]) else target["host"] + ":"
    return f"{host}{cwd}/.orberad/uploads/<batch>/"


def _uploaded(entry: dict | None, files: dict[str, str]) -> dict[str, str]:
    """name -> rel of files that reached the agent and are what would be written now."""
    if not entry or not entry.get("rels"):
        return {}
    same = entry.get("files") == {n: ccrender.sha(t) for n, t in files.items()}
    return {r["name"]: r["rel"] for r in entry["rels"]} if same else {}


def build(handle: Any, req: Request, eid: str | None = None) -> Plan:
    """The dry run for `req`."""
    note = check_note(req.note)
    threads = handle.threads()
    if threads.promoted():
        raise Refused("busy", PROMOTED)
    draft = _Draft(handle, req, eid)
    n = draft.entry["turns"] if req.again else req.turns
    turns = pick_turns(threads, req.turn, n)
    models_on = draft.conf.models_on
    draft.admit()
    target = draft.target()
    # a second send says of its agent what the first one said, so that the same files stay valid
    asked = draft.entry if req.again else target
    thread_md, stats = ccrender.render_thread(turns, models_on=models_on)
    sent = turns[stats["dropped"] :]
    request_md = ccrender.render_request(draft.eid, sent, asked, stats, models_on=models_on)
    files = {"REQUEST.md": request_md, "thread.md": thread_md}
    sizes = {name: len(text.encode()) for name, text in files.items()}
    prompt = ccrender.prompt_text(
        draft.eid,
        {
            "turns": stats["turns"],
            "thread_bytes": sizes["thread.md"],
            "request_bytes": sizes["REQUEST.md"],
        },
        note,
    )
    if REF_TOKEN.search(prompt):  # core would add data of its own to what was shown
        raise Refused("bad_request", "the message cannot hold @name:id references")
    rels = _uploaded(draft.entry, files) if req.again else {}
    if req.again:
        target["upload"] = not rels
    shown = ccrender.shown_prompt(prompt, sizes)
    for name, rel in rels.items():
        shown = shown.replace(f".orberad/uploads/<batch>/{name}", rel)
    if stats["dropped"]:
        draft.warnings.append(f"older turns left out to fit the size cap: {stats['dropped']}")
    if req.again and draft.entry.get("maybe"):
        draft.warnings.append(
            "The message may have arrived already: look at the agent before you send it again"
        )
    entry = draft.entry
    preview = {
        "dry_run": True,
        "id": draft.eid,
        "turn": req.turn,
        "turns": [t.get("seq") for t in sent],
        "reasons": reasons(turns[-1], models_on),
        "reason_lines": reason_lines(turns[-1], models_on),
        "target": target,
        "repos": draft.repos,
        "choices": draft.choices,
        "agents": draft.agents,
        "dir": _where(draft, target, rels),
        "prompt": shown,
        "files": {name: {"bytes": sizes[name], "text": text} for name, text in files.items()},
        "stats": {**stats, "bytes": sum(sizes.values())},
        "warnings": draft.warnings,
        "blocked": draft.blocked,
        "digest": ccrender.digest(files, shown, target, _seen(entry)),
        "today": draft.ledger.today(draft.conf.per_day),
        "sent": public_entry(entry) if entry else None,
    }
    return Plan(preview, files, prompt, target)


def _seen(entry: dict[str, Any] | None) -> list[Any]:
    """What was known of an earlier send of this turn: a confirm holds only while it is so."""
    return [entry["id"], entry["status"], entry.get("tries")] if entry else []


def public_entry(entry: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "at", "status", "mode", "ref", "sid", "error", "maybe")
    return {k: entry.get(k) for k in keys}
