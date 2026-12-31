"""The less usual ways through the sheet in a real browser: a dry run that got old, a message that
may have arrived, a fresh start, an answer that never comes, keys only, a viewer and a concierge
that runs as an agent."""

from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect

from browserview import REFUSED, SIZES, earlier, shot, turn_of, two_turns, view_of
from concierge_tree import needs_concierge
from realserver import CE

pytestmark = [needs_concierge, pytest.mark.e2e, pytest.mark.usefixtures("one_browser")]


def in_view(page, locator) -> bool:
    """Whether all of it is on the screen without scrolling, and nothing lies over it."""
    box, screen = locator.bounding_box(), page.viewport_size
    inside = box["y"] >= 0 and box["y"] + box["height"] <= screen["height"] + 1
    return inside and locator.evaluate(
        """e => { const b = e.getBoundingClientRect();
                  const at = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
                  return e.contains(at) || at.contains(e); }"""
    )


def start_by_the_new_form(real, page, prompt: str) -> str:
    """Start an agent in the checkout as a person does: on the page New agent; its ref."""
    page.goto(real.server.url.rstrip("/") + "/app/new")
    page.get_by_role("radio", name="Fake").check(force=True)
    box = page.get_by_role("combobox", name="Directory")
    box.fill(str(real.project))
    box.press("Escape")  # the list of directories
    page.get_by_label("Prompt").fill(prompt)
    page.get_by_role("button", name="Start agent").click()
    page.wait_for_url(re.compile(r"/app/agents/"))
    [ref] = real.cards()
    real.idle(ref)
    return ref


def test_a_changed_agent_is_shown_again_before_it_gets_anything(real) -> None:
    failed, good = two_turns(real)
    ref = real.confirm(failed["id"], real.preview(failed["id"]))["ref"]
    real.idle(ref)
    real.restart()  # the confirm rate is two a minute
    sid = real.cards()[ref]["sid"]
    with view_of(real, allow=[REFUSED]) as (page, view):
        turn = turn_of(view, good)
        turn.hover()
        turn.get_by_test_id("ce-send").click()
        page.get_by_test_id(f"esc-agent-{sid}").click()
        send = page.get_by_test_id("esc-send")
        expect(send).to_have_text(f"Send to {sid}")
        expect(send).to_be_enabled()
        before = page.get_by_test_id("esc-prompt").text_content()

        real.post(f"/api/agents/{ref}/send", {"text": "good morning"})
        real.idle(ref)
        send.click()
        said = page.get_by_test_id("esc-blocked")
        expect(said).to_have_text("The conversation or the agent changed: review it again")
        assert in_view(page, said)
        expect(send).to_be_enabled()
        assert page.get_by_test_id("esc-prompt").text_content() != before  # a new dry run
        shot(page, "stale-desktop")
        assert real.said(ref).count("Concierge escalation") == real.said(ref).count(
            real.said_of(failed["id"])["entry"]["id"]
        )
        send.click()
        expect(turn.get_by_test_id("ce-sent")).to_have_text(f"Sent to {sid}", timeout=30000)
    assert list(real.cards()) == [ref]


@pytest.mark.parametrize("name,size", SIZES)
def test_the_doubt_about_a_message_is_beside_the_button(real, name, size) -> None:
    failed, good = two_turns(real)
    ref = real.agent("tidy the docs folder")
    sid = real.cards()[ref]["sid"]
    earlier(real, failed, status="sending", ref=ref, sid=sid, maybe=True)  # nobody is at it
    earlier(real, good, status="unclear", error="host_down")
    with view_of(real, size, "light", name == "phone") as (page, view):
        turn = turn_of(view, failed)
        expect(turn.get_by_test_id("ce-status")).to_contain_text("may have arrived")
        turn.get_by_test_id("ce-again").click()
        warning = page.get_by_test_id("esc-warn")
        expect(warning).to_contain_text("may have arrived already")
        expect(page.get_by_test_id("esc-send")).to_be_enabled()
        shot(page, f"maybe-{name}")
        assert in_view(page, warning) and in_view(page, page.get_by_test_id("esc-send"))
        page.get_by_test_id("esc-cancel").click()

        turn = turn_of(view, good)
        turn.get_by_test_id("ce-anew").click()
        expect(warning).to_contain_text("look at the agents list first")
        send = page.get_by_test_id("esc-send")
        expect(send).to_have_text("Send to new agent")
        expect(send).to_be_enabled()
        shot(page, f"anew-{name}")
        assert in_view(page, warning)
        send.click()
        expect(turn.get_by_test_id("ce-sent")).to_be_visible(timeout=30000)
    assert len(real.cards()) == 2


def test_an_answer_that_does_not_come_offers_nothing_to_press_again(real) -> None:
    failed, _ = two_turns(real)
    with view_of(real, allow=[REFUSED]) as (page, view):
        turn = turn_of(view, failed)
        turn.get_by_test_id("ce-send").click()
        send = page.get_by_test_id("esc-send")
        expect(send).to_be_enabled()

        def lose(route) -> None:
            route.fetch()  # the server does it all, the page never hears of it
            route.abort()

        page.route(f"**{CE}/confirm", lose)
        send.click()
        expect(page.locator(".toast", has_text="No answer yet")).to_be_visible(timeout=30000)
        expect(page.get_by_test_id("esc-sheet")).to_have_count(0)
        expect(turn.get_by_test_id("ce-sent")).to_contain_text("Sent to")
    assert len(real.cards()) == 1


@pytest.mark.parametrize("name,size", SIZES)
def test_the_sheet_offers_an_agent_started_by_the_new_form(real, name, size) -> None:
    failed, _ = two_turns(real)
    with view_of(real, size, "light", name == "phone") as (page, view):
        other = page.context.new_page()  # the concierge stays as it is in this one
        ref = start_by_the_new_form(real, other, "tidy the docs folder")
        other.close()
        sid = real.cards()[ref]["sid"]
        turn_of(view, failed).get_by_test_id("ce-send").click()
        row = page.get_by_test_id(f"esc-agent-{sid}")
        expect(row).to_contain_text("started by a person")
        expect(row).to_contain_text("demo-project")
        # the program picks no agent
        expect(page.get_by_test_id("esc-target-new").locator("input[type=radio]")).to_be_checked()
        expect(page.get_by_test_id("esc-goes-on")).to_have_count(0)
        row.click()
        expect(page.get_by_test_id("esc-goes-on")).to_contain_text("earlier conversation goes on")
        expect(page.get_by_test_id("esc-send")).to_have_text(f"Send to {sid}")
        expect(page.get_by_test_id("esc-send")).to_be_enabled()
        shot(page, f"person-{name}")


def test_keys_alone_send_a_turn(real) -> None:
    failed, _ = two_turns(real)
    with view_of(real) as (page, view):
        turn = turn_of(view, failed)
        view.locator(".cc-ta").focus()
        for _ in range(30):
            page.keyboard.press("Shift+Tab")
            if turn.get_by_test_id("ce-send").evaluate("e => e === document.activeElement"):
                break
        expect(turn.get_by_test_id("ce-send")).to_be_focused()
        shot(page, "keys-turn")
        page.keyboard.press("Enter")
        send = page.get_by_test_id("esc-send")
        expect(send).to_be_enabled()
        for _ in range(5):
            if send.evaluate("e => e === document.activeElement"):
                break
            page.keyboard.press("Tab")
        expect(send).to_be_focused()
        shot(page, "keys-sheet")
        page.keyboard.press("Enter")
        expect(turn.get_by_test_id("ce-sent")).to_contain_text("Sent to", timeout=30000)


def test_a_viewer_sees_no_button_and_gets_no_dry_run(real) -> None:
    failed, _ = two_turns(real)
    with view_of(real, allow=[REFUSED], role="viewer") as (page, _view):
        page.wait_for_timeout(1500)
        expect(page.get_by_test_id("ce-send")).to_have_count(0)
        for path in (f"{CE}/state?turns={failed['id']}", f"{CE}/state"):
            assert page.evaluate("p => fetch(p).then(r => r.status)", path) == 403
        assert "logo" not in page.locator("body").inner_text()


def test_no_button_while_the_concierge_runs_as_an_agent(real) -> None:
    failed, _ = two_turns(real)
    ref = real.agent("tidy the docs folder")
    real.stop()
    (thread,) = real.home.rglob("plugins/concierge/thread.json")
    data = json.loads(thread.read_text(encoding="utf-8"))
    data["promoted"] = {"ref": ref, "sid": ref[-6:], "at": data["turns"][0]["at"]}
    thread.write_text(json.dumps(data), encoding="utf-8")
    real.start()
    with view_of(real) as (page, view):
        expect(view.get_by_role("button", name="Return to quick mode")).to_be_visible()
        expect(turn_of(view, failed)).to_be_visible()
        page.wait_for_timeout(1000)
        expect(page.get_by_test_id("ce-send")).to_have_count(0)
        shot(page, "promoted-desktop")
        view.get_by_role("button", name="Return to quick mode").click()
        page.get_by_role("dialog").get_by_role("button", name=re.compile("Return")).click()
        expect(turn_of(view, failed).get_by_test_id("ce-send")).to_be_visible()
        expect(page.get_by_test_id("ce-send")).to_have_count(2)  # not under the agent's own note
