"""CC-328: Spektrix Link ticket pages (Greenhouse, Lookingglass), read for their exact dates without Claude.

A Spektrix Link page is an empty <div id="root"> that JavaScript fills in, so its HTML has no dates. The app loads them from public
files on app.spektrix-link.com (its robots.txt allows CultureCrewBot), which are read here instead:
- websites/<the page's host, dots as underscores>/config.json names the Spektrix client (no such file: not a Spektrix Link site)
- clients/<client>/events/<EventId>.json: one show, every instance with its start and whether it's cancelled
- clients/<client>/eventsView.json: every show on sale; the one whose title matches is then read from its own file, so a sold-out
  night isn't missing (the list's availableInstanceDates leaves it out)
Every request is web.fetch's (our user agent, robots.txt, public addresses, spacing), to app.spektrix-link.com and nowhere else:
system.spektrix.com (pictures, the API) refuses us and is never fetched. Nothing here goes to Claude.
"""
import json
import re
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

from . import fetch as web
from .jsonld import BY_SOURCE
from .pagetext import page_text
from .rules import norm_title
from .readers import FoundEvent, Performance

BASE = "https://app.spektrix-link.com/"
LOADER = "webcomponents.spektrix.com"  # every Spektrix Link page loads Spektrix's web components from here
MAX_SHOWS = 400
_HOST = re.compile(r"^[a-z0-9][a-z0-9.-]{0,200}$")
_CLIENT = re.compile(r"^[A-Za-z0-9_-]{1,80}$")  # goes into a path: nothing that could change which file is asked for
_EVENT_ID = re.compile(r"^[0-9]{1,12}$")
_START = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})")


def is_spektrix_link(html: str) -> bool:
    return LOADER in html


def _get(path: str) -> object:
    """One of the app's public files, parsed. A 404 is NotFound; a file that isn't JSON is a FetchError (try again later)."""
    page = web.fetch(BASE + path, ai=False)  # the text goes to no model, so a robots AI opt-out doesn't apply
    if urlsplit(page.url).hostname != "app.spektrix-link.com":
        raise web.FetchError("a Spektrix Link file redirected somewhere else")
    try:
        return json.loads(page.text)
    except ValueError as e:
        raise web.FetchError("a Spektrix Link file wasn't JSON") from e


def _client(host: str) -> str | None:
    """The Spektrix client the site's config file names, or None when the site has none (it isn't a Spektrix Link site)."""
    try:
        config = _get(f"websites/{host.replace('.', '_')}/config.json")
    except web.NotFound:
        return None
    client = config.get("client") if isinstance(config, dict) else None
    return client if isinstance(client, str) and _CLIENT.fullmatch(client) else None


def _event_id(url: str) -> str | None:
    """The EventId of an EventAvailability?EventId=… page (any case of the name), when it is a plain number."""
    for k, v in parse_qs(urlsplit(url).query).items():
        if k.lower() == "eventid" and v and _EVENT_ID.fullmatch(v[0]):
            return v[0]
    return None


def _shows(starts: list) -> list[Performance]:
    """Date and HH:MM of each start ("2027-03-11T19:30:00", the theater's own clock), in order, once each."""
    out: list[Performance] = []
    for s in starts:
        m = _START.match(s) if isinstance(s, str) else None
        p = Performance(date=m.group(1), time=m.group(2)) if m else None
        if p and p not in out:
            out.append(p)
    return sorted(out, key=lambda p: (p.date, p.time or ""))[:MAX_SHOWS]


def _found(data: dict, starts: list, source_kind: str) -> FoundEvent | None:
    title = data.get("name")
    if not isinstance(title, str) or not title.strip() or data.get("attribute_Canceled") is True:
        return None
    kind, category = BY_SOURCE.get(source_kind, ("other", None))
    shows = _shows(starts)
    return FoundEvent(title=title.strip()[:300], kind=kind, category=category, performances=shows,
                      begin_date=shows[0].date if shows else None, end_date=shows[-1].date if shows else None)


def _of_event_file(data: object, source_kind: str) -> FoundEvent | None:
    """One show's file: every instance that isn't cancelled."""
    if not isinstance(data, dict) or not isinstance(data.get("instances"), list):
        return None
    starts = [i.get("start") for i in data["instances"] if isinstance(i, dict) and i.get("cancelled") is not True]
    return _found(data, starts, source_kind)


def read(page: web.Page, source_kind: str, title: str = "", same: Callable[[str, str], bool] | None = None) -> list[FoundEvent] | None:
    """The shows a Spektrix Link page lists, with their performances; None when it isn't a Spektrix Link page (the caller reads it
    as before). An EventAvailability?EventId= page is that one show; any other page is the client's events list, and with a
    title, only the show `same(found title, title)` accepts. [] when it is Spektrix Link but names no show with dates.
    web.Blocked (a refusal) and web.FetchError (not now) are the caller's."""
    host = (urlsplit(page.url).hostname or "").lower()
    if not is_spektrix_link(page.text) or not _HOST.fullmatch(host):
        return None
    if page_text(page.text, page.url)[0].strip():  # a Link page is always blank: a readable page that loads Spektrix's widgets is read as before,
        return None                                # and it must not fail because the app is down
    client = _client(host)
    if client is None:
        return None
    eid = _event_id(page.url)
    if eid:
        try:
            found = _of_event_file(_get(f"clients/{client}/events/{eid}.json"), source_kind)
        except web.NotFound:
            return []
        return [found] if found and found.performances else []
    listed = _get(f"clients/{client}/eventsView.json")
    out: list[FoundEvent] = []
    entries = [e for e in listed if isinstance(e, dict) and isinstance(e.get("name"), str)] if isinstance(listed, list) else []
    if title:  # the show named exactly first: "X: Student Matinee" listed before "X" must not give X its dates
        entries.sort(key=lambda e: norm_title(e["name"]) != norm_title(title))
    for e in entries:
        name = e["name"]
        if title and not (same(name, title) if same else name.strip() == title.strip()):
            continue
        found = _found(e, e.get("availableInstanceDates") or [], source_kind)
        number = re.match(r"[0-9]{1,12}(?=[A-Za-z])", str(e.get("id") or ""))  # "4801ANHP…" is event 4801
        if found and title and number:
            try:  # its own file has every show, a sold-out one too
                found = _of_event_file(_get(f"clients/{client}/events/{number.group(0)}.json"), source_kind) or found
            except web.NotFound:
                pass
        if found and found.performances:
            out.append(found)
            if title:
                break
    return out
