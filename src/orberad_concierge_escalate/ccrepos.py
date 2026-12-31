"""The configured checkouts, and the agents in one of them that may be given a conversation.

Those are the agents this plugin started (its own record says which) and, on this machine, the
agents that a person started (core's ``started_by`` on the record says so). Everything a command
is run on comes from the config file (or from where core itself put an agent this plugin started
there); never from a request, a record's refs or an agent's own words.
"""

from __future__ import annotations

import os
import subprocess
from typing import Any

from orberad.hosts import inventory, transport
from orberad.kernel import log
from orberad.kernel.errors import OrberadError

from .conf import Conf, Repo

_log = log.get("concierge-escalate")

REUSE_STATES = ("idle", "done")
REUSE_MAX = 8
GIT_TIMEOUT_S = 8.0


def label(repo: Repo) -> str:
    return f"{repo.host}:{repo.path}" if repo.host else repo.path


def is_local(host: str) -> bool:
    return not host or host == inventory.own()


def repo_rows(backend: Any, conf: Conf) -> list[dict[str, Any]]:
    """The configured checkouts with whether their machine answers."""
    far = {h.name: h for h in backend.hosts()} if any(r.host for r in conf.repos) else {}
    out = []
    for repo in conf.repos:
        why = ""
        if not is_local(repo.host):
            row = far.get(repo.host)
            if row is None:
                why = "this machine is not in the inventory"
            elif row.mode != "node":
                why = "agents cannot be started on this machine"
            elif not row.up or row.stale:
                why = "the machine does not answer"
        out.append(
            {
                "id": repo.id,
                "host": repo.host,
                "path": repo.path,
                "label": label(repo),
                "up": not why,
                "why": why,
            }
        )
    return out


def missing(backend: Any, repo: Repo) -> str:
    """Why the directory of an up machine cannot be used, or ""."""
    host = None if is_local(repo.host) else repo.host
    try:
        found = backend.complete_dir(host=host, path=repo.path.rstrip("/") + "/")
    except OrberadError:
        return "the machine does not answer"
    return "" if found.exists else "there is no such directory"


def _run_git(host: str, root: str) -> str:
    argv = ["git", "-C", root, "worktree", "list", "--porcelain"]
    if is_local(host):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        done = subprocess.run(  # noqa: S603 - a constant command on a configured directory
            argv, capture_output=True, timeout=GIT_TIMEOUT_S, env=env, check=False
        )
        code, out = done.returncode, done.stdout
    else:
        conf = inventory.get(host)
        code, out, _ = transport.get(conf).run(conf, argv, timeout=GIT_TIMEOUT_S)
    return out.decode("utf-8", "replace") if code == 0 else ""


def worktrees(host: str, root: str) -> tuple[str, ...]:
    """The worktrees of the repository at `root`, itself included; empty when git says nothing."""
    try:
        text = _run_git(host, root)
    except (OrberadError, OSError, subprocess.SubprocessError) as error:
        _log.debug("no worktrees of %s: %s", root, error)
        return ()
    return tuple(t[len("worktree ") :] for t in text.splitlines() if t.startswith("worktree "))


def _inside(cwd: str, root: str) -> bool:
    return cwd == root or cwd.startswith(root.rstrip("/") + "/")


def _gitdir(tree: str) -> str:
    """Where the ``.git`` file of a linked worktree points; "" for anything else."""
    try:
        with open(os.path.join(tree, ".git"), "rb") as handle:  # a directory fails here
            text = handle.read(4096).decode("utf-8", "replace")
    except OSError:
        return ""
    if not text.startswith("gitdir: "):
        return ""
    return os.path.realpath(os.path.join(tree, text[len("gitdir: ") :].strip()))


def _common(root: str) -> str:
    """The git directory that the worktrees of the checkout with its top at `root` share; "" when
    `root` is not the top of a checkout (a directory inside one does not stand for all of it)."""
    own = os.path.join(root, ".git")
    if os.path.isdir(own):
        return os.path.realpath(own)
    parent = os.path.dirname(_gitdir(root))
    return os.path.dirname(parent) if os.path.basename(parent) == "worktrees" else ""


def _linked(root: str, seen: dict) -> tuple[str, ...]:
    """The linked worktrees of the local checkout at `root`, each with its ``.git`` pointing back:
    what git lists alone can name any directory."""
    if ("", root) not in seen:
        common = _common(root)
        listed = [os.path.realpath(t) for t in worktrees("", root)] if common else []
        home = os.path.join(common, "worktrees")
        seen[("", root)] = tuple(t for t in listed if os.path.dirname(_gitdir(t)) == home)
    return seen[("", root)]


def local_inside(cwd: str, root: str, seen: dict) -> bool:
    """Whether the directory `cwd` of this machine, with every symbolic link followed, is in the
    checkout at `root` or in a git worktree of it."""
    if not os.path.isabs(cwd) or not root:
        return False
    real, top = os.path.realpath(cwd), os.path.realpath(os.path.expanduser(root))
    if not os.path.isdir(real):
        return False
    return _inside(real, top) or any(_inside(real, tree) for tree in _linked(top, seen))


def still_there(cwd: str, host: str, root: str, seen: dict) -> bool:
    """Whether `cwd` is in the checkout at `root` or in a git worktree of it."""
    if not cwd or not root:
        return False
    if is_local(host):
        return local_inside(cwd, root, seen)
    if _inside(cwd, root):
        return True
    if (host, root) not in seen:
        seen[(host, root)] = worktrees(host, root)
    return any(_inside(cwd, tree) for tree in seen[(host, root)])


def _free(state: str, question: Any) -> bool:
    return state in REUSE_STATES and not question


def _card_free(card: Any) -> bool:
    return not (card.host_stale or card.sub) and _free(card.state, card.question)


def _row(card: Any, repo: Repo, by: str, cwd: str, state_since: str) -> tuple[str, dict]:
    return (
        card.last_event_at or card.state_since,
        {
            "ref": card.ref,
            "sid": card.sid,
            "host": card.host,
            "cwd": cwd,
            "place": cwd if is_local(repo.host) else f"{repo.host}:{cwd}",
            "kind": card.kind,
            "model": card.model or "",
            "state": card.state,
            "state_since": state_since,
            "task": card.title[:50],
            "repo": repo.id,
            "by": by,
        },
    )


def _own(cards: dict, started: list[dict], conf: Conf, seen: dict) -> dict[str, tuple]:
    """The agents this plugin started, from its own record."""
    configured = {(r.host, r.path): r for r in conf.repos}
    found: dict[str, tuple] = {}
    for entry in started:
        ref = entry["ref"]
        repo = configured.get((entry["repo"]["host"], entry["repo"]["path"]))
        card = cards.get(ref)
        if ref in found or repo is None or card is None or not _card_free(card):
            continue
        if still_there(card.cwd, repo.host, entry.get("cwd") or "", seen):
            found[ref] = _row(card, repo, "plugin", card.cwd, card.state_since)
    return found


def _record(backend: Any, ref: str) -> dict[str, Any]:
    """The record of an agent of this machine, read now."""
    try:
        return backend.agent(ref).record
    except OrberadError:
        return {}


def _persons(backend: Any, cards: dict, conf: Conf, seen: dict, known: dict) -> dict[str, tuple]:
    """The agents of this machine that a person started and that are in a configured checkout of
    this machine. What another machine says of who started an agent proves nothing."""
    here = inventory.own()
    repos = [r for r in conf.repos if is_local(r.host)]
    found: dict[str, tuple] = {}
    for ref, card in cards.items():
        if ref in known or not repos or card.host != here or not ref.startswith(f"{here}/"):
            continue
        if card.started_by != "person" or not _card_free(card):
            continue
        if not any(local_inside(card.cwd, r.path, seen) for r in repos):
            continue
        record = _record(backend, ref)  # the card may be a moment old
        if record.get("started_by") != "person" or record.get("parent"):
            continue
        if not _free(record.get("state"), record.get("question")):
            continue
        cwd = record.get("cwd") or ""
        repo = next((r for r in repos if local_inside(cwd, r.path, seen)), None)
        if repo is not None:
            found[ref] = _row(card, repo, "person", cwd, record.get("state_since"))
    return found


def reuse_candidates(
    backend: Any, cards: dict[str, Any], started: list[dict[str, Any]], conf: Conf
) -> list[dict[str, Any]]:
    """Idle or done agents with no open question, in a configured checkout: those this plugin
    started (`started` is the own record) and those a person started on this machine. Newest
    first; `cards` are the fleet's."""
    seen: dict = {}
    found = _own(cards, started, conf, seen)
    found.update(_persons(backend, cards, conf, seen, found))
    newest = sorted(found.values(), key=lambda item: item[0], reverse=True)
    return [row for _, row in newest]
