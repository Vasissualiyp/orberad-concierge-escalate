"""The configured checkouts, and the agents started earlier that are still in one of them.

Everything a command is run on comes from the config file (or from where core itself put an agent
this plugin started there); never from a request, a record's refs or an agent's own words.
"""

from __future__ import annotations

import os
import subprocess
from typing import Any

from agentctl_core.hosts import inventory, transport
from agentctl_core.kernel import log
from agentctl_core.kernel.errors import ActlError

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
    except ActlError:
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
    except (ActlError, OSError, subprocess.SubprocessError) as error:
        _log.debug("no worktrees of %s: %s", root, error)
        return ()
    return tuple(t[len("worktree ") :] for t in text.splitlines() if t.startswith("worktree "))


def _inside(cwd: str, root: str) -> bool:
    return cwd == root or cwd.startswith(root.rstrip("/") + "/")


def still_there(cwd: str, host: str, root: str, seen: dict) -> bool:
    """Whether `cwd` is in the checkout at `root` or in a git worktree of it."""
    if not cwd or not root:
        return False
    if _inside(cwd, root):
        return True
    if (host, root) not in seen:
        seen[(host, root)] = worktrees(host, root)
    return any(_inside(cwd, tree) for tree in seen[(host, root)])


def reuse_candidates(
    cards: dict[str, Any], started: list[dict[str, Any]], conf: Conf
) -> list[dict[str, Any]]:
    """Idle or done agents that this plugin started and that are still in a configured checkout,
    newest first, at most 8. `started` is the own record; `cards` are the fleet's."""
    configured = {(r.host, r.path): r for r in conf.repos}
    found: dict[str, tuple[str, dict]] = {}
    seen: dict = {}
    for entry in started:
        ref = entry["ref"]
        repo = configured.get((entry["repo"]["host"], entry["repo"]["path"]))
        card = cards.get(ref)
        if ref in found or repo is None or card is None:
            continue
        if card.host_stale or card.sub or card.state not in REUSE_STATES or card.question:
            continue
        if not still_there(card.cwd, repo.host, entry.get("cwd") or "", seen):
            continue
        found[ref] = (
            card.last_event_at or card.state_since,
            {
                "ref": ref,
                "sid": card.sid,
                "host": card.host,
                "cwd": card.cwd,
                "kind": card.kind,
                "model": card.model or "",
                "state": card.state,
                "state_since": card.state_since,
                "task": card.title[:50],
                "repo": repo.id,
            },
        )
    newest = sorted(found.values(), key=lambda item: item[0], reverse=True)
    return [row for _, row in newest[:REUSE_MAX]]
