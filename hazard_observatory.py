"""Python-rendered global agency reports and a progressively enhanced map."""

from collections import Counter
from datetime import date
from functools import lru_cache
from html import escape
import json
import math
import re
import unicodedata
from urllib.parse import urlencode, urlsplit

if __package__:
    from .seismic_coastlines import COASTLINES
    from .seismic_observatory import _globe_geography, _timestamp, _xyz
else:
    from seismic_coastlines import COASTLINES
    from seismic_observatory import _globe_geography, _timestamp, _xyz


AGENCIES = {
    "eonet": ("NASA EONET", "https://eonet.gsfc.nasa.gov/", "nasa.gov", "Latest geometry observation"),
    "gdacs": ("GDACS", "https://www.gdacs.org/", "gdacs.org", "Report modification"),
    "ifrc": ("IFRC GO", "https://go.ifrc.org/emergencies/all", "ifrc.org", "Reported emergency start"),
}
PALETTE = {
    "Wildfire": "#ff9869", "Volcano": "#ff7382", "Severe storm": "#af9bff",
    "Tropical cyclone": "#d0a1f8", "Flood": "#70c8f4", "Earthquake": "#ffd078",
    "Drought": "#e9ba71", "Landslide": "#b7ce83", "Snow": "#c6e9ff",
    "Sea and lake ice": "#8ee4de", "Dust and haze": "#e8b293",
}
DEFAULT_COLOR = "#b0cbd2"
STATE_LABELS = {"fresh": "Feed retrieved", "stale": "Cached response", "unavailable": "Feed unavailable"}


def _h(value):
    return escape(str(value), quote=True)


def _link(source, hazard, auto, q):
    query = {"source": source, "hazard": hazard, "auto": str(auto).lower()}
    if q:
        query["q"] = q
    return "/hazards?" + _h(urlencode(query))


def _agency_link(url, source):
    if not isinstance(url, str):
        return ""
    try:
        parsed = urlsplit(url)
        suffix = AGENCIES[source][2]
        hostname = parsed.hostname or ""
        if (parsed.scheme == "https" and (hostname == suffix or hostname.endswith("." + suffix))
                and not parsed.username and not parsed.password and parsed.port in (None, 443)):
            return _h(url)
    except ValueError:
        return ""
    return ""


def _located(event):
    def coordinate(value, limit):
        return type(value) in (int, float) and math.isfinite(value) and abs(value) <= limit
    return coordinate(event.get("latitude"), 90) and coordinate(event.get("longitude"), 180)


def _category(event):
    return event.get("category") or "Unclassified"


def _categories(event):
    return event.get("categories") or [_category(event)]


def _key(label):
    folded = unicodedata.normalize("NFKD", label.casefold())
    return "".join(c for c in folded if not unicodedata.combining(c)).replace("-", " ").strip()


def _search_key(label):
    # IFRC and GDACS use both spellings. Preserve provider labels everywhere they are displayed.
    return re.sub(r"\bviet\s+nam\b", "vietnam", _key(label))


def _countries(event):
    return event.get("countries") or []


def _matches(event, terms):
    names = _search_key(" ".join([event["title"], event.get("country") or "", *_countries(event)]))
    return all(term in names for term in terms)


@lru_cache(maxsize=1)
def _flat_coastlines():
    # Split the path at the antimeridian to avoid a false line across the map.
    parts = []
    for line in COASTLINES:
        previous = None
        for lon, lat in line:
            mode = "M" if previous is None or abs(lon - previous) > 180 else "L"
            parts.append(f"{mode}{(180 + lon) * 2:.1f},{(90 - lat) * 2:.1f}")
            previous = lon
    return "".join(parts)


def _flat_map(points):
    grid = "".join(f"M{x} 0v360" for x in range(60, 720, 60))
    grid += "".join(f"M0 {y}h720" for y in range(60, 360, 60))
    marks = []
    for provider, event in points:
        x, y = (180 + event["longitude"]) * 2, (90 - event["latitude"]) * 2
        color = PALETTE.get(_category(event), DEFAULT_COLOR)
        marks.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.4" fill="{color}" stroke="#142c38">'
                     f'<title>{_h(AGENCIES[provider][0])} · {_h(event["title"])}</title></circle>')
    return (f'<svg viewBox="0 0 720 360" role="img" aria-label="World map of {len(points)} located agency reports">'
            f'<rect width="720" height="360" rx="6" fill="#173342"/><path d="{grid}" stroke="#385866" '
            f'fill="none"/><path d="{_flat_coastlines()}" fill="none" stroke="#adc7c8" stroke-width="0.85"/>'
            f'{"".join(marks)}</svg>')


def _source_date(event):
    value = event.get("time_utc")
    if isinstance(value, str) and (len(value) == 10 or event.get("time_precision") == "day"):
        try:
            return date.fromisoformat(value[:10]).strftime("%d %b %Y")
        except ValueError:
            return "Unavailable"
    return _timestamp(value)


def _scene(points):
    mapped = []
    for provider, event in points:
        category = _category(event)
        mapped.append({
            "xyz": _xyz(event["latitude"], event["longitude"]), "r": 4.2,
            "color": PALETTE.get(category, DEFAULT_COLOR), "place": event["title"],
            "detail": f'{AGENCIES[provider][0]} · {category} · {_source_date(event)}',
        })
    content = {"camera": [18, 12], **_globe_geography(), "points": mapped}
    return (json.dumps(content, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            .replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e"))


def _source_card(provider, snap):
    name, url, _, clock = AGENCIES[provider]
    state = snap.get("state", "unavailable")
    status = STATE_LABELS.get(state, STATE_LABELS["unavailable"])
    count = len(snap.get("events", []))
    unique = snap.get("unique_count")
    count_label = f"{count:,} records in this feed selection"
    if isinstance(unique, int) and unique > count:
        count_label = f"{count:,} of {unique:,} eligible source records displayed"
    retrieved = _timestamp(snap.get("retrieved_at"))
    measure = f'<p>{count_label} · Retrieved {retrieved}</p>' if state != "unavailable" else ""
    notice = ""
    if state != "fresh":
        notice = (f'<p role="status">{_h(snap.get("message") or status)} '
                  f'Last attempt {_timestamp(snap.get("last_attempt_at"))}.</p>')
    return f"""<article class="feed-card" data-source-status="{provider}" data-state="{_h(state)}" data-retrieved-at="{_h(snap.get('retrieved_at') or '')}">
<div class="feed-title"><a href="{url}">{name} ↗</a><span class="feed-state">{status}</span></div>
<p>{_h(snap.get("scope") or "")}</p>{measure}<p class="clock">Record timestamp · {clock}</p>{notice}</article>"""


def _row(provider, event):
    name = _h(event["title"])
    url = _agency_link(event.get("url"), provider)
    if url:
        name = f'<a href="{url}" rel="noopener noreferrer">{name}</a>'
    countries = _countries(event)
    country = ", ".join(_h(value) for value in countries)
    place = event.get("country")
    if not country:
        country = "Country unspecified"
        if place:
            country = f'{_h(place)}<span class="detail">Agency-reported place · Country unspecified</span>'
    elif place and _key(place) not in {_key(name) for name in [*countries, ", ".join(countries)]}:
        country += f'<span class="detail">Agency-reported place · {_h(place)}</span>'
    location = "Coordinates unavailable"
    if _located(event):
        location = f'{event["latitude"]:.2f}°, {event["longitude"]:.2f}°'
        if event.get("location_basis"):
            location += " · " + _h(event["location_basis"])
    category = ", ".join(_h(value) for value in _categories(event))
    level = _h(event.get("alert_level") or "")
    alert = f'<span class="detail">GDACS alert · {level}</span>' if provider == "gdacs" and level else ""
    return (f'<tr data-source="{provider}" data-event-id="{_h(event["id"])}"><td>{name}'
            f'<span class="detail">{AGENCIES[provider][0]}</span></td><td>{category}{alert}</td>'
            f'<td>{country}<span class="detail">{location}</span></td>'
            f'<td>{_source_date(event)}<span class="detail">{_h(event.get("time_basis") or AGENCIES[provider][3])}</span></td></tr>')


def hazard_page(snapshots, source="all", hazard="all", *, auto=True, q=""):
    """Render bounded agency snapshots. The route retrieves the selected source(s)."""
    feeds = {k: snapshots[k] for k in AGENCIES if k in snapshots and source in ("all", k)}
    records = [(provider, event) for provider, snap in feeds.items() for event in snap.get("events", [])]
    categories = sorted({name for _, event in records for name in _categories(event)})
    by_key = {_key(name): name for name in categories}
    hazard = by_key.get(_key(hazard), hazard) if _key(hazard) != "all" else "all"
    terms = _search_key(q).split()
    rows = [(k, e) for k, e in records if (hazard == "all" or hazard in _categories(e)) and _matches(e, terms)]
    countries = sorted({country for _, e in records for country in _countries(e)}, key=_key)
    suggestions = "".join(f'<option value="{_h(country)}"></option>' for country in countries)
    rows.sort(key=lambda item: item[1].get("time_utc") or "", reverse=True)
    points = [(k, e) for k, e in rows if _located(e)]
    classes = Counter(_category(e) for _, e in rows)
    fresh_count = sum(snap.get("state") == "fresh" for snap in feeds.values())
    state = "fresh" if feeds and fresh_count == len(feeds) else "stale"
    all_unavailable = not feeds or all(s.get("state") == "unavailable" for s in feeds.values())
    if all_unavailable:
        state = "unavailable"
    status = {"fresh": "Feeds retrieved", "stale": "Partial or cached coverage", "unavailable": "Feeds unavailable"}[state]
    tabs = "".join(f'<a href="{_link(k, hazard, auto, q)}" aria-current="{"page" if k == source else "false"}">{label}</a>'
                   for k, label in [("all", "All sources")] + [(k, a[0]) for k, a in AGENCIES.items()])
    choices = ["all"] + categories
    if hazard not in choices:
        choices.append(hazard)
    options = "".join(f'<option value="{_h(c)}"{" selected" if c == hazard else ""}>'
                      f'{"All hazard types" if c == "all" else _h(c)}</option>' for c in choices)
    legend = "".join(f'<li><svg width="10" height="10" aria-hidden="true"><circle cx="5" cy="5" r="4.5" '
                     f'fill="{PALETTE.get(cat, DEFAULT_COLOR)}"/></svg> {_h(cat)} <b>{num:,}</b></li>'
                     for cat, num in sorted(classes.items(), key=lambda pair: (-pair[1], pair[0])))
    if rows:
        register = (f'<div class="table-scroll" tabindex="0" role="region" aria-label="Scrollable agency reports"><table>'
                    f'<caption class="sr">{len(rows):,} agency reports ordered by the date supplied by each agency.</caption>'
                    '<thead><tr><th scope="col">Report / source</th><th scope="col">Hazard</th>'
                    '<th scope="col">Reported location</th><th scope="col">Source date (UTC)</th></tr></thead>'
                    f'<tbody>{"".join(_row(k, e) for k, e in rows)}</tbody></table></div>')
    else:
        msg = "Feed data is unavailable." if all_unavailable else "No matching reports in the returned records."
        register = f'<p class="empty">{msg}</p>'
    cards = "".join(_source_card(k, snap) for k, snap in feeds.items())
    summary = "Coverage unavailable" if all_unavailable else f"{len(rows):,} {'report' if len(rows) == 1 else 'reports'} · {len(points):,} mapped"
    no_point = f" · {len(rows) - len(points):,} without coordinates" if len(rows) > len(points) else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Global hazard observatory · SZL Seismic Review</title>
<link rel="stylesheet" href="/assets/observatory.css"><link rel="stylesheet" href="/assets/hazard-observatory.css">
<script defer src="/assets/observatory.js"></script></head>
<body class="hazards" data-autorefresh="{int(auto)}"><a class="skip" href="#main">Skip to observatory</a>
<header><div class="headinner"><a class="brand" href="/">SZL <span>Seismic Review</span></a>
<nav aria-label="Workspace"><a href="/#catalogue">Review desk</a><a href="/live">Earthquakes</a><a href="/hazards" aria-current="page">Global hazards</a></nav></div></header>
<main id="main"><div class="title-row"><div><h1>Global hazard observatory</h1>
<p>Track NASA observations, GDACS alerts and IFRC humanitarian emergency reports around the world.</p></div>
<a class="refresh" href="{_link(source, hazard, not auto, q)}">{'Pause auto-refresh' if auto else 'Enable auto-refresh'}</a></div>
<div class="filterbar"><nav class="sources" aria-label="Hazard data source">{tabs}</nav>
<form method="get" action="/hazards"><label for="hazard">Hazard type</label>
<input type="hidden" name="source" value="{_h(source)}"><input type="hidden" name="auto" value="{str(auto).lower()}">
<select id="hazard" name="hazard">{options}</select><label for="place">Place</label>
<input type="search" id="place" name="q" maxlength="160" value="{_h(q)}" list="countries" placeholder="Country or report title">
<datalist id="countries">{suggestions}</datalist><button type="submit">Apply</button></form></div>
<div id="readout"><div class="instrument"><section class="map-panel" aria-labelledby="locations">
<div class="panel-top"><div><h2 id="locations">Reported locations</h2><p class="subtle">{summary}{no_point}</p></div>
<span class="state {state}">{status}</span></div>
<div class="globe-stage" id="globe-stage"><div id="static-globe">{_flat_map(points)}</div>
<canvas id="globe" hidden tabindex="0" role="img" aria-label="Hazard locations. Arrow keys rotate the globe, plus and minus zoom, and Home resets the view. All reports appear in the event register."></canvas>
<div id="globe-tools" hidden aria-label="Globe controls"><button type="button" data-view="in" aria-label="Zoom in">+</button>
<button type="button" data-view="out" aria-label="Zoom out">−</button><button type="button" data-view="reset">Reset</button></div>
<output id="point-info" hidden></output></div>
{f'<ul class="legend" aria-label="Report counts by primary hazard">{legend}</ul>' if legend else ''}
<p class="map-note">Markers show reported or representative locations. Event footprints can extend well beyond a marker.</p></section>
<aside class="source-panel" aria-labelledby="coverage"><div class="panel-top"><h2 id="coverage">Source coverage</h2></div>
{cards}<p class="freshness" id="poll-status" aria-live="polite">{'Checks for updates every five minutes while open.' if auto else 'Automatic updates paused.'}</p></aside></div>
<section class="catalogue" aria-labelledby="register"><div><h2 id="register">Event register</h2>
<p>Each row comes from one agency. Reports can overlap, and the feeds cover selected events worldwide. <a href="/api/hazard-places">Full place index (JSON)</a></p></div>{register}</section>
<script type="application/json" id="globe-scene">{_scene(points)}</script></div></main>
<footer><span>SZL Holdings · Seismic Review</span><div><a href="https://severeweather.wmo.int/">Official weather warnings</a> ·
<a href="https://alertingauthority.wmo.int/">National alerting authorities</a> ·
<a href="https://www.naturalearthdata.com/">Natural Earth coastlines</a></div></footer></body></html>"""
