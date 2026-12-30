"""The button and the sheet in a real browser, over the real server of the other tests: desktop
and phone, light and dark. Pictures go to ``tests/browser/shots/``; the console stays clean."""

from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect

from browserview import SIZES, earlier, shot, two_turns, view_of
from concierge_tree import needs_concierge

THEMES = ["light", "dark"]

pytestmark = [needs_concierge, pytest.mark.e2e, pytest.mark.usefixtures("one_browser")]


def opacity(locator) -> str:
    return locator.evaluate("e => getComputedStyle(e.closest('.ce-action')).opacity")


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("name,size", SIZES)
def test_send_a_failed_turn(real, name, size, theme) -> None:
    failed, good = two_turns(real)
    phone = name == "phone"
    with view_of(real, size, theme, phone) as (page, view):
        strong = view.locator(f'.cc-turn[data-id="{failed["id"]}"] [data-testid=ce-send]')
        quiet = view.locator(f'.cc-turn[data-id="{good["id"]}"] [data-testid=ce-send]')
        expect(strong).to_have_class(re.compile("ce-strong"))
        expect(quiet).not_to_have_class(re.compile("ce-strong"))
        if phone:
            assert opacity(quiet) == "1"
            for button in (strong, quiet):
                box = button.bounding_box()
                assert box["width"] >= 44 and box["height"] >= 44, box
        else:
            view.locator(".cc-ta").hover()
            assert opacity(quiet) == "0" and opacity(strong) == "1"
            view.locator(f'.cc-turn[data-id="{good["id"]}"]').hover()
            expect(quiet.locator("..")).to_have_css("opacity", "1")
            view.locator(".cc-ta").hover()
            quiet.focus()
            expect(quiet.locator("..")).to_have_css("opacity", "1")
        shot(page, f"turns-{name}-{theme}")

        strong.click()
        sheet = page.get_by_test_id("esc-sheet")
        expect(sheet).to_be_visible()
        expect(page.get_by_test_id("esc-note")).not_to_be_focused()
        expect(page.get_by_test_id("esc-reasons")).to_contain_text("cannot do it")
        send = page.get_by_test_id("esc-send")
        expect(send).to_be_enabled()
        expect(page.get_by_test_id("esc-today")).to_have_text("0 of 5 today")
        expect(page.get_by_test_id("esc-target-new")).to_contain_text("~/demo-project")
        shot(page, f"sheet-{name}-{theme}")  # waits until the sheet has slid in
        if phone:
            box, screen = send.bounding_box(), page.viewport_size
            assert box["y"] + box["height"] <= screen["height"] + 1 and box["height"] >= 44, box

        # a change asks again, and the button waits for the newest dry run
        held = []

        def hold(route):
            held.append(route)

        page.route("**/concierge-escalate/preview", hold)
        page.get_by_test_id("esc-turns-minus").click()
        expect(send).to_be_disabled()
        for route in held:
            route.continue_()
        page.unroute("**/concierge-escalate/preview")
        expect(page.get_by_test_id("esc-turns-n")).to_have_text("5")
        expect(send).to_be_enabled()
        page.get_by_test_id("esc-note").fill("use the colours of the docs")
        what = page.get_by_test_id("esc-what")
        if not what.evaluate("e => e.open"):
            what.locator("summary").click()
        expect(page.get_by_test_id("esc-prompt")).to_contain_text("use the colours of the docs")
        expect(page.get_by_test_id("esc-prompt")).to_contain_text("[orberad] attached files")
        expect(page.get_by_test_id("esc-file-REQUEST.md")).to_contain_text("Concierge escalation")
        expect(send).to_be_enabled()
        page.get_by_test_id("esc-prompt").scroll_into_view_if_needed()
        shot(page, f"what-{name}-{theme}")

        send.click()
        # a confirm waits for the new agent to be able to read
        expect(page.locator(".toast", has_text="Sent to")).to_be_visible(timeout=30000)
        expect(sheet).to_have_count(0)
        turn = view.locator(f'.cc-turn[data-id="{failed["id"]}"]')
        expect(turn.get_by_test_id("ce-sent")).to_contain_text("Sent to")
        expect(turn.get_by_test_id("ce-send")).to_have_count(0)
        shot(page, f"sent-{name}-{theme}")
        turn.get_by_test_id("ce-sent").click()
        expect(page).to_have_url(re.compile(r"/app/.*box1"))


@pytest.mark.parametrize("name,size", SIZES)
def test_what_did_not_arrive_and_an_unclear_start(real, name, size) -> None:
    failed, good = two_turns(real)
    ref = real.agent("tidy the docs folder")
    sid = real.cards()[ref]["sid"]
    earlier(real, failed, status="started", ref=ref, sid=sid, error="not_ready")
    earlier(real, good, status="unclear", error="host_down")
    phone = name == "phone"
    with view_of(real, size, "dark" if phone else "light", phone) as (page, view):
        first = view.locator(f'.cc-turn[data-id="{failed["id"]}"]')
        second = view.locator(f'.cc-turn[data-id="{good["id"]}"]')
        expect(first.get_by_test_id("ce-status")).to_contain_text("did not reach it")
        expect(second.get_by_test_id("ce-status")).to_have_text("Unclear: look at the agents list")
        expect(second.get_by_test_id("ce-anew")).to_be_visible()
        expect(second.get_by_test_id("ce-again")).to_have_count(0)
        shot(page, f"notsent-{name}")
        first.get_by_test_id("ce-again").click()
        expect(page.get_by_test_id("esc-target-again")).to_contain_text("The same agent")
        send = page.get_by_test_id("esc-send")
        expect(send).to_have_text(re.compile("Send again to"))
        expect(send).to_be_enabled()
        shot(page, f"again-{name}")
        send.click()
        expect(first.get_by_test_id("ce-sent")).to_contain_text("Sent to")
        assert list(real.cards()) == [ref]


def test_no_button_without_a_configured_checkout(real) -> None:
    config = real.home / "config" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(re.sub(r"(?m)^repos = .*$", "repos = []", text), encoding="utf-8")
    real.restart()
    real.ask("draw a logo for demo-project")
    with view_of(real) as (page, view):
        expect(view.locator(".cc-turn")).to_have_count(1)
        page.wait_for_timeout(1000)
        expect(page.get_by_test_id("ce-send")).to_have_count(0)
