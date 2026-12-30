"""The concierge in a browser of a paired device, and what the browser tests share."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from agentctl_core.auth.pairing import Pairing
from agentctl_core.kernel.clock import iso
from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import browser
from agentctl_core.web.cmd import new_pairing

from realserver import CANNOT, Real

SHOTS = Path(__file__).resolve().parent / "browser" / "shots"
SIZES = [("desktop", browser.DESKTOP), ("phone", browser.PHONE)]
GOOD = "The date picker closes as soon as a day is chosen; that is how it was designed."
# what the browser says about a request that a test makes fail on purpose
REFUSED = r"Failed to load resource"


@contextmanager
def view_of(real: Real, size=browser.DESKTOP, theme="light", phone=False, allow=(), role="owner"):
    """The concierge in a browser of a paired device: (page, view)."""
    with browser.browser_page("chromium", size, theme) as page:
        watch = browser.watch_console(page)
        for pattern in allow:
            watch.allow(pattern)
        pairing = Pairing(Paths.from_env({"ACTL_HOME": str(real.home)}))
        link = new_pairing(pairing, real.server.url.rstrip("/"), name="", role=role)["link"]
        browser.paired_page(real.server, page, link)
        if phone:
            page.goto(real.server.url.rstrip("/") + "/app/dock/concierge")
        else:
            page.locator(".dock-tab[data-dock=concierge]").click()
        view = page.locator(".cc-view")
        if role == "owner":
            view.locator(".cc-ta").wait_for()
        yield page, view
        browser.assert_clean(watch)


def shot(page, name: str) -> None:
    SHOTS.mkdir(exist_ok=True)
    page.evaluate("() => document.fonts.ready")
    page.wait_for_timeout(400)
    page.screenshot(path=SHOTS / f"{name}.png")


def two_turns(real: Real) -> tuple[dict, dict]:
    failed = real.ask("draw a logo for demo-project")
    real.script([{"text": GOOD}, {"result": "", "cost": 0}])
    good = real.ask("why does the date picker close?")
    real.script([{"text": CANNOT}, {"result": "", "cost": 0}])
    return failed, good


def turn_of(view, turn: dict):
    return view.locator(f'.cc-turn[data-id="{turn["id"]}"]')


def earlier(real: Real, turn: dict, **entry) -> None:
    """Write what an earlier confirm of this turn left in the plugin's own store."""
    folder = real.home / "state" / "plugins" / "concierge-escalate"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "entries.json"
    found = json.loads(path.read_text())["entries"] if path.exists() else []
    base = {
        "id": f"ce-300317-17000{len(found)}-0a1b", "turn": turn["id"], "at": iso(), "mode": "new",
        "ref": None, "sid": None, "error": None, "turns": 1, "tries": 1, "kind": "fake",
        "model": "", "cwd": str(real.project.resolve()),
        "repo": {"host": "", "path": "~/demo-project"},
    }  # fmt: skip
    path.write_text(json.dumps({"v": 1, "entries": [*found, {**base, **entry}]}))
