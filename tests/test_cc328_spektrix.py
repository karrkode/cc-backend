"""CC-328: Spektrix Link ticket pages (an empty <div id="root"> that JavaScript fills in) are read from the app's public files,
with no Claude call. The files are trimmed copies of Greenhouse's (tests/data/spektrix); pages are served from a dict, never the web."""
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
from sqlalchemy import select

from app.discovery import fetch as web
from app.discovery import run as runner
from app.discovery import spektrix
from app.discovery.readers import FoundEvent
from app.discovery.run import _same_show, check_spektrix, read_event_page
from app.discovery.store import record
from app.models import DiscoveredItem
from app.stats import today_in_chicago

from .test_discovery import make_source, pages  # noqa: F401 - pages is a fixture
from .test_discovery_tickets import SmartClaude

DATA = Path(__file__).parent / "data" / "spektrix"
APP = "https://app.spektrix-link.com/"
SHELL = ('<html><head><script src="https://webcomponents.spektrix.com/stable/webcomponents-loader.js"></script></head>'
         '<body><div id="root"></div></body></html>')
OWN = "https://purchase.goodman.example/EventAvailability?EventId=4801"
LIST = "https://purchase.goodman.example/Events"
TODAY = today_in_chicago()


def load(name):
    return (DATA / name).read_text()


def serve(served, *, event=True, view=True, config=True):
    if config:
        served[APP + "websites/purchase_goodman_example/config.json"] = {"html": load("config.json")}
    else:
        served[APP + "websites/purchase_goodman_example/config.json"] = web.NotFound("page not found (HTTP 404)")
    if event:
        served[APP + "clients/greenhousetheatercenter/events/4801.json"] = {"html": load("event_4801.json")}
    served[APP + "clients/greenhousetheatercenter/events/5801.json"] = web.NotFound("page not found (HTTP 404)")  # "6 Years Old": only the list has it
    if view:
        served[APP + "clients/greenhousetheatercenter/eventsView.json"] = {"html": load("events_view.json")}


def shell(url):
    return web.Page(url=url, status=200, text=SHELL)


class NoClaude:
    """Any call to Claude fails the test."""
    def __init__(self):
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kw):
        raise AssertionError("Claude was called")


def a_gilgamesh(db, url=OWN, note=""):
    s = make_source(db)
    s.pages = [*s.pages, "https://purchase.goodman.example/"]
    record(db, s, FoundEvent(title="The Epic of Gilgamesh", url=url, kind="production", category="Theater"), "")
    db.commit()
    item = db.scalar(select(DiscoveredItem))
    item.dates_note = note
    return s, item


# ---- the reader ---------------------------------------------------------------------------

def test_an_event_page_gives_every_show_that_isnt_cancelled(pages):  # noqa: F811
    served, calls = pages
    serve(served)
    found = spektrix.read(shell(OWN), "theater")
    assert len(found) == 1 and found[0].title == "The Epic of Gilgamesh"
    # five nights in the file; the second is cancelled
    assert [(p.date, p.time) for p in found[0].performances] == [
        ("2027-03-11", "19:30"), ("2027-03-13", "19:30"), ("2027-03-14", "14:30"), ("2027-04-18", "14:30")]
    assert (found[0].begin_date, found[0].end_date) == ("2027-03-11", "2027-04-18")
    assert {u for u, _ in calls} == {APP + "websites/purchase_goodman_example/config.json",
                                     APP + "clients/greenhousetheatercenter/events/4801.json"}


def test_a_list_page_is_matched_by_title_and_read_from_the_shows_own_file(pages):  # noqa: F811
    served, calls = pages
    serve(served)
    found = spektrix.read(shell(LIST), "theater", "The Epic of Gilgamesh - Tickets", _same_show)
    assert [e.title for e in found] == ["The Epic of Gilgamesh"] and len(found[0].performances) == 4  # its own file, cancelled left out
    assert APP + "clients/greenhousetheatercenter/events/4801.json" in [u for u, _ in calls]
    assert spektrix.read(shell(LIST), "theater", "A Different Show", _same_show) == []  # no title matches: no dates for it


def test_a_list_falls_back_to_the_dates_on_sale_when_the_shows_file_is_gone(pages):  # noqa: F811
    served, _ = pages
    serve(served, event=False)
    served[APP + "clients/greenhousetheatercenter/events/4801.json"] = web.NotFound("page not found (HTTP 404)")
    found = spektrix.read(shell(LIST), "theater", "6 Years Old", _same_show)
    assert [e.title for e in found] == ["6 Years Old"] and len(found[0].performances) == 7


def test_a_whole_list_without_a_title_and_a_cancelled_show(pages):  # noqa: F811
    served, _ = pages
    serve(served)
    view = json.loads(load("events_view.json"))
    view[0]["attribute_Canceled"] = True
    served[APP + "clients/greenhousetheatercenter/eventsView.json"] = {"html": json.dumps(view)}
    assert [e.title for e in spektrix.read(shell(LIST), "theater")] == ["The Epic of Gilgamesh"]  # the cancelled show isn't listed


def test_a_site_that_isnt_spektrix_link_is_read_as_before(pages):  # noqa: F811
    served, calls = pages
    assert spektrix.read(web.Page(url=OWN, status=200, text="<h1>Hamlet</h1>"), "theater") is None and calls == []  # no loader: no request
    serve(served, config=False)  # the loader is there (Spektrix's own widgets) but the site has no Link config
    assert spektrix.read(shell(OWN), "theater") is None


def test_a_refusal_is_the_callers_and_nothing_but_the_apps_files_are_asked_for(pages):  # noqa: F811
    served, calls = pages
    served[APP + "websites/purchase_goodman_example/config.json"] = web.Blocked("app.spektrix-link.com's robots.txt asks crawlers not to read this page")
    with pytest.raises(web.Blocked):
        spektrix.read(shell(OWN), "theater")
    serve(served)
    spektrix.read(shell(OWN), "theater"), spektrix.read(shell(LIST), "theater", "6 Years Old", _same_show)
    hosts = {urlparse(u).hostname for u, _ in calls}
    assert hosts == {"app.spektrix-link.com"} and all(u.startswith(APP) for u, _ in calls)  # so system.spektrix.com is never asked


def test_what_goes_into_a_path_is_checked(pages):  # noqa: F811
    served, calls = pages
    served[APP + "websites/purchase_goodman_example/config.json"] = {"html": json.dumps({"client": "../x/../../y"})}
    assert spektrix.read(shell(OWN), "theater") is None  # a client name that isn't a plain name is no client
    serve(served)
    spektrix.read(shell("https://purchase.goodman.example/EventAvailability?EventId=4801/../1"), "theater", "6 Years Old", _same_show)
    assert not any("../" in u for u, _ in calls)  # an EventId that isn't a number is the list page


# ---- discovery ----------------------------------------------------------------------------

def test_an_own_page_that_is_spektrix_link_gives_its_shows_with_no_claude_call(db, pages):  # noqa: F811
    served, _ = pages
    serve(served)
    served[OWN] = {"html": SHELL}
    _, item = a_gilgamesh(db)
    _, out = read_event_page(db, NoClaude(), item, TODAY, "x")
    assert out.status == "ok" and out.pages_read == 0 and out.tokens_in == 0
    assert [p["date"] for p in item.performances] == ["2027-03-11", "2027-03-13", "2027-03-14", "2027-04-18"]
    assert item.performances[0]["time"] == "19:30" and item.title == "The Epic of Gilgamesh"
    assert item.dates_note.startswith("Exact dates read from") and item.spektrix_looked_at is not None


def test_a_tickets_link_that_is_spektrix_link_gives_the_dates_by_title_and_claude_only_picks_the_link(db, pages):  # noqa: F811
    served, calls = pages
    serve(served)
    served["https://goodman.example/gilgamesh"] = {"html": f'<h1>Gilgamesh</h1><a href="{LIST}">Buy Tickets</a>'}
    served[LIST] = {"html": SHELL}
    _, item = a_gilgamesh(db, "https://goodman.example/gilgamesh")
    claude = SmartClaude(1, [FoundEvent(title="The Epic of Gilgamesh", kind="production", category="Theater")])
    runner._look_for_dates(db, claude, item, item.source, shell("https://goodman.example/gilgamesh") if False else
                           web.Page(url="https://goodman.example/gilgamesh", status=200, text=served["https://goodman.example/gilgamesh"]["html"]),
                           TODAY, runner.Outcome(status="ok"))
    assert len(claude.calls) == 1  # the link question; no page was read by Claude
    assert [p["date"] for p in item.performances][0] == "2027-03-11" and len(item.performances) == 4
    assert item.dates_note.startswith(f"Exact dates read from {LIST}")


def test_a_list_with_no_such_show_says_so(db, pages):  # noqa: F811
    served, _ = pages
    serve(served)
    served["https://goodman.example/hamlet"] = {"html": f'<a href="{LIST}">Buy Tickets</a>'}
    served[LIST] = {"html": SHELL}
    _, item = a_gilgamesh(db, "https://goodman.example/hamlet")
    item.title = "Hamlet"
    runner._look_for_dates(db, SmartClaude(1), item, item.source,
                           web.Page(url="https://goodman.example/hamlet", status=200, text=served["https://goodman.example/hamlet"]["html"]),
                           TODAY, runner.Outcome(status="ok"))
    assert not item.performances and "lists no dates for this show" in item.dates_note


def test_a_refusing_spektrix_host_is_noted_like_any_refused_page(db, pages):  # noqa: F811
    served, _ = pages
    serve(served)
    served[APP + "websites/purchase_goodman_example/config.json"] = web.Blocked("app.spektrix-link.com refused the request (HTTP 403)")
    served["https://goodman.example/gilgamesh"] = {"html": f'<a href="{LIST}">Buy Tickets</a>'}
    served[LIST] = {"html": SHELL}
    _, item = a_gilgamesh(db, "https://goodman.example/gilgamesh")
    claude = SmartClaude(1)
    out = runner.Outcome(status="ok")
    runner._look_for_dates(db, claude, item, item.source, web.Page(url="https://goodman.example/gilgamesh", status=200, text=served["https://goodman.example/gilgamesh"]["html"]), TODAY, out)
    assert item.dates_note.startswith(f"Refused: {LIST}") and len(claude.calls) == 1 and not item.performances


def test_a_blank_page_is_never_sent_to_claude_and_its_note_says_so(db, pages):  # noqa: F811
    served, calls = pages
    served[OWN] = {"html": '<html><body><div id="root"></div><script>x()</script></body></html>'}
    _, item = a_gilgamesh(db)
    _, out = read_event_page(db, NoClaude(), item, TODAY, "x")
    assert out.status == "ok" and item.dates_note == "Its page is blank without JavaScript" and [u for u, _ in calls] == [OWN]
    # the dates page too: Claude picks the link, but is never paid to read the empty page
    served["https://goodman.example/g"] = {"html": f'<a href="{LIST}">Buy Tickets</a>'}
    served[LIST] = {"html": '<div id="root"></div>'}
    item.dates_note = ""
    claude = SmartClaude(1)
    runner._look_for_dates(db, claude, item, item.source, web.Page(url="https://goodman.example/g", status=200, text=served["https://goodman.example/g"]["html"]), TODAY, runner.Outcome(status="ok"))
    assert len(claude.calls) == 1 and "blank without JavaScript" in item.dates_note


def test_a_page_that_is_not_spektrix_is_read_by_claude_as_before(db, pages):  # noqa: F811
    served, _ = pages
    served[OWN] = {"html": "<h1>The Epic of Gilgamesh</h1><p>March 11 at 7:30</p>"}
    _, item = a_gilgamesh(db)
    claude = SmartClaude(1, [FoundEvent(title="The Epic of Gilgamesh", kind="production", category="Theater")])
    read_event_page(db, claude, item, TODAY, "x")
    assert len(claude.calls) >= 1


# ---- items already waiting ----------------------------------------------------------------

def test_a_waiting_item_gets_one_more_look_and_then_never_again(db, pages):  # noqa: F811
    served, calls = pages
    serve(served)
    served[OWN] = {"html": SHELL}
    _, item = a_gilgamesh(db, note="No tickets or calendar link on its page")
    rows = check_spektrix(db, TODAY)
    assert len(rows) == 1 and rows[0][1].status == "ok"
    assert len(item.performances) == 4 and item.dates_note.startswith("Exact dates read from") and item.spektrix_looked_at is not None
    before = len(calls)
    assert check_spektrix(db, TODAY) == [] and len(calls) == before  # marked: not looked at again


def test_the_look_follows_a_dates_page_the_note_names_and_marks_a_page_that_isnt_spektrix(db, pages):  # noqa: F811
    served, _ = pages
    serve(served)
    served["https://goodman.example/gilgamesh"] = {"html": "<h1>Gilgamesh</h1>"}
    served[LIST] = {"html": SHELL}
    _, item = a_gilgamesh(db, "https://goodman.example/gilgamesh", note=f"Read {LIST}: it lists no dates for this show")
    check_spektrix(db, TODAY)
    assert len(item.performances) == 4 and f"from {LIST}" in item.dates_note
    other = DiscoveredItem(source_id=item.source_id, key="k2", title="Other", url="https://goodman.example/other", kind="production",
                           category="Theater", status="new", dates_note="No tickets or calendar link on its page", performances=[],
                           first_seen_at=datetime.now(UTC), last_seen_at=datetime.now(UTC), changes={}, detail_checks=[])
    db.add(other); db.commit()
    served["https://goodman.example/other"] = {"html": "<h1>Other</h1>"}
    rows = check_spektrix(db, TODAY)
    assert rows[0][1].notes[-1] == "no Spektrix Link page" and other.spektrix_looked_at is not None


def test_a_failing_page_is_looked_at_once_not_every_hour_and_an_item_without_a_note_isnt_looked_at(db, pages):  # noqa: F811
    served, calls = pages
    served[OWN] = web.FetchError("purchase.goodman.example didn't answer in time")
    _, item = a_gilgamesh(db, note="No tickets or calendar link on its page")
    rows = check_spektrix(db, TODAY)
    assert rows[0][1].notes[-1] == "no Spektrix Link page" and item.spektrix_looked_at is not None  # not asked again next hour
    n = len(calls)
    assert check_spektrix(db, TODAY) == [] and len(calls) == n
    item.dates_note, item.spektrix_looked_at = "", None
    assert check_spektrix(db, TODAY) == []  # no note: the normal first look does it


def test_a_refused_page_is_not_asked_again(db, pages):  # noqa: F811
    served, calls = pages
    serve(served)
    served["https://goodman.example/gilgamesh"] = web.Blocked("refused (HTTP 403)")
    served[LIST] = web.Blocked("refused (HTTP 403)")
    _, item = a_gilgamesh(db, "https://goodman.example/gilgamesh", note=f"Refused: {LIST}: refused (HTTP 403)")
    check_spektrix(db, TODAY)
    assert LIST not in [u for u, _ in calls]
    item.spektrix_looked_at, item.dates_note = None, "Its page was not read: refused (HTTP 403)"
    n = len(calls)
    check_spektrix(db, TODAY)
    assert len(calls) == n  # its own page said no too


def test_a_readable_page_that_loads_spektrix_widgets_never_waits_on_the_app(db, pages):  # noqa: F811
    served, calls = pages
    served[APP + "websites/purchase_goodman_example/config.json"] = web.FetchError("app.spektrix-link.com didn't answer in time")
    page = web.Page(url=OWN, status=200, text=SHELL.replace('<div id="root"></div>', "<h1>The Epic of Gilgamesh</h1><p>March 11</p>"))
    assert spektrix.read(page, "theater") is None and calls == []  # readable: not a Link page, no request at all


def test_the_show_named_exactly_beats_one_that_only_contains_its_name(pages):  # noqa: F811
    served, _ = pages
    serve(served)
    view = json.loads(load("events_view.json"))
    matinee = {**view[1], "name": "The Epic of Gilgamesh: Student Matinee", "id": "9901ANX", "availableInstanceDates": ["2027-03-20T10:00:00"]}
    served[APP + "clients/greenhousetheatercenter/eventsView.json"] = {"html": json.dumps([matinee, *view])}
    found = spektrix.read(shell(LIST), "theater", "The Epic of Gilgamesh", _same_show)
    assert [e.title for e in found] == ["The Epic of Gilgamesh"]
