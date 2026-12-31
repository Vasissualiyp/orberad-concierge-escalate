"""``orberad concierge-escalate``: the dry run only. Sending is confirmed on the page, because core
cannot tell a person from an agent that hides on a command line. Refused inside an agent."""

from __future__ import annotations

import argparse
import json
from typing import Any, TextIO

from orberad.agents import rails
from orberad.kernel.errors import NotFound, Refused
from orberad.kernel.store import JsonStore

from . import app, ccescalate, ccrender

PAGE = "app/dock/concierge"


def _refuse_agent() -> None:
    if rails.cli_actor().agent is not None:
        raise Refused("inside_agent", "this is for a person; an agent cannot send a conversation")


def _link(handle: Any) -> str:
    """The public address, else the running server's, else the default of this machine."""
    config = handle.booted.config
    base = config.get("web.public_url", None)
    if not base:
        state = JsonStore(handle.booted.paths.state_dir / "web.json").read()
        base = next((u for u in state.get("urls") or [] if u.startswith("http")), None)
    base = base or f"http://127.0.0.1:{config.get('web.port', None) or 8790}/"
    return base.rstrip("/") + "/" + PAGE


def _newest(handle: Any) -> str:
    turns = handle.threads().turns(n=ccescalate.TURNS_MAX)
    done = [t for t in turns if t.get("engine") != "agent"]
    if not done:
        raise NotFound("there is no finished turn to send")
    return done[-1]["id"]


def _choice(handle: Any, args: argparse.Namespace) -> int | None:
    """The configured choice with this kind and model."""
    if args.kind is None and args.model is None:
        return None
    for choice in handle.conf().choices:
        if args.kind in (None, choice.kind) and args.model in (None, choice.model):
            return choice.id
    raise Refused("bad_request", "that kind and model are not among the configured choices")


def text(preview: dict[str, Any]) -> str:
    """CLI text of a dry run."""
    target = preview["target"]
    if target["mode"] == "new":
        who = f"new {target['kind']}/{target['model'] or 'default'} in {target['path']}"
        if target["host"]:
            who += f" on {target['host']}"
    else:
        who = f"agent {target.get('sid') or target['ref']}"
        if target.get("cwd"):
            who += f" in {target['cwd']}"
        who += " (its earlier conversation goes on)"
    lines = [f"turns: {len(preview['turns'])}", f"target: {who}"]
    lines += [f"reason: {r}" for r in preview["reason_lines"]]
    lines.append(
        "files: " + ", ".join(f"{n} {ccrender.kb(v['bytes'])}" for n, v in preview["files"].items())
    )
    lines.append(f"directory: {preview['dir']}")
    lines += [f"warning: {w}" for w in preview["warnings"]]
    if preview["blocked"]:
        lines.append(f"blocked: {preview['blocked']}")
    lines += ["prompt:", preview["prompt"]]
    for name, value in preview["files"].items():
        lines += [f"--- {name} ---", value["text"].rstrip("\n")]
    return "\n".join(lines)


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--turn", help="the turn (default: the newest finished one)")
        parser.add_argument("--turns", type=int, default=ccescalate.TURNS_DEFAULT, help="1 to 12")
        parser.add_argument("--agent", metavar="REF", help="an idle agent in a configured checkout")
        parser.add_argument("--kind", help="the harness of a configured choice")
        parser.add_argument("--model", help="the model of a configured choice")
        parser.add_argument("--note", default="", help="extra instruction for the agent")
        parser.add_argument("--json", action="store_true")

    @staticmethod
    def run(args: argparse.Namespace, out: TextIO) -> int:
        _refuse_agent()
        handle = app.get()
        if not ccescalate.TURNS_MIN <= args.turns <= ccescalate.TURNS_MAX:
            raise Refused("bad_request", "--turns is 1 to 12")
        request = ccescalate.Request(
            args.turn or _newest(handle),
            args.turns,
            choice=_choice(handle, args),
            agent=args.agent,
            note=args.note,
        )
        preview = ccescalate.build(handle, request).preview
        link = _link(handle)
        if args.json:
            print(json.dumps({**preview, "confirm_at": link}), file=out)
            return 0
        print(text(preview), file=out)
        print(f"\nNothing was sent. Sending is confirmed on the page: {link}", file=out)
        return 0
