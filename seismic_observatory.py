"""Python-authored earthquake observatory with a locally served interactive globe."""

import html
import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import urlencode, urlsplit

if __package__:
    from .seismic_coastlines import COASTLINES
else:
    from seismic_coastlines import COASTLINES


SOURCES = {
    "usgs": ("USGS", "Worldwide", "https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php", "world"),
    "jma": ("JMA", "Japan", "https://www.data.jma.go.jp/eqev/data/daily_map/index.html", "japan"),
    "igp": ("IGP", "Peru", "https://ultimosismo.igp.gob.pe/", "peru"),
}
CAMERAS = {"world": ("Pacific", 17, 169), "japan": ("Japan", 36, 138), "peru": ("Peru", -12, -76)}
PALETTE = ("#ffb872", "#eb718b", "#ae9cff", "#a9bfcc")
DEPTH_LABELS = ("< 70 km", "70 to <300 km", "≥ 300 km", "Unknown")


def _escape(value):
    return html.escape(str(value), quote=True)


def _timestamp(value):
    if not value:
        return "Unavailable"
    try:
        date = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if date.tzinfo is None:
            return "Unavailable"
        return date.astimezone(timezone.utc).strftime("%d %b %Y · %H:%M UTC")
    except (TypeError, ValueError, OverflowError):
        return "Unavailable"


def _label(value, places=1):
    if value is None:
        return "—"
    return f"{value:.{places}f}"


def _link(source, region, auto):
    return "/live?" + _escape(urlencode({"source": source, "region": region, "auto": str(auto).lower()}))


def _source_link(value, source):
    if not isinstance(value, str):
        return ""
    try:
        parts = urlsplit(value)
        suffix = {"usgs": "usgs.gov", "jma": "jma.go.jp", "igp": "igp.gob.pe"}[source]
        host = parts.hostname or ""
        return _escape(value) if parts.scheme == "https" and (host == suffix or host.endswith("." + suffix)) else ""
    except ValueError:
        return ""


def _bucket(depth):
    if depth is None:
        return 3
    if depth < 70:
        return 0
    return 1 if depth < 300 else 2


def _size(magnitude):
    return 3.4 if magnitude is None else min(16.0, max(3.4, 2.5 + 1.65 * float(magnitude)))


def _xyz(lat, lon, radius=1.0):
    phi, lam = math.radians(lat), math.radians(lon)
    return tuple(round(v, 5) for v in (
        radius * math.cos(phi) * math.cos(lam), radius * math.cos(phi) * math.sin(lam), radius * math.sin(phi)
    ))


@lru_cache(maxsize=1)
def _globe_geography():
    grid = [[(lon, lat) for lon in range(-180, 181, 5)] for lat in range(-60, 61, 30)]
    grid += [[(lon, lat) for lat in range(-90, 91, 5)] for lon in range(-180, 180, 30)]
    return {"coast": [[_xyz(lat, lon) for lon, lat in line] for line in COASTLINES],
            "grid": [[_xyz(lat, lon) for lon, lat in line] for line in grid]}


def globe_figure(events, region):
    return {**_globe_geography(), "camera": CAMERAS[region][1:], "points": [
        {"xyz": _xyz(e["latitude"], e["longitude"]), "r": _size(e["magnitude"])*.48,
         "color": PALETTE[_bucket(e["depth_km"])], "place": e["place"] or e["id"],
         "detail": f'M {_label(e["magnitude"])} · {_label(e["depth_km"])} km · {_timestamp(e["time_utc"])}'}
        for e in events
    ]}


def _projection(lat0, lon0):
    phi0, lam0 = math.radians(lat0), math.radians(lon0)
    s0, c0 = math.sin(phi0), math.cos(phi0)

    def project(lon, lat):
        phi, d = math.radians(lat), math.radians(lon) - lam0
        c, s = math.cos(phi), math.sin(phi)
        visible = s0 * s + c0 * c * math.cos(d) >= 0
        return visible, 300 + 160*c*math.sin(d), 175 - 160*(c0*s - s0*c*math.cos(d))

    return project


@lru_cache(maxsize=3)
def _static_geography(region):
    project = _projection(*CAMERAS[region][1:])

    def segment(lines):
        pieces = []
        for line in lines:
            visible = False
            for lon, lat in line:
                face, x, y = project(lon, lat)
                if face:
                    pieces.append(f"{'L' if visible else 'M'}{x:.1f},{y:.1f}")
                visible = face
        return "".join(pieces)
    grid = [[(lon, lat) for lon in range(-180, 181, 5)] for lat in range(-60, 61, 30)]
    grid += [[(lon, lat) for lat in range(-90, 91, 5)] for lon in range(-180, 180, 30)]
    return (f'<path d="{segment(grid)}" stroke="#56798a" stroke-width=".7" fill="none"/>'
            f'<path d="{segment(COASTLINES)}" stroke="#a1c9ce" stroke-width="1" fill="none"/>')


def _static_globe(events, region):
    project = _projection(*CAMERAS[region][1:])
    dots = []
    for e in events:
        visible, x, y = project(e["longitude"], e["latitude"])
        if visible:
            dots.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{_size(e["magnitude"])*.43:.1f}" '
                        f'fill="{PALETTE[_bucket(e["depth_km"])]}" opacity=".9"/>')
    return (f'<svg viewBox="0 0 600 350" role="img" aria-label="Earthquake epicentres, '
            f'{CAMERAS[region][0]} view"><circle cx="300" cy="175" r="160" fill="#25445a" '
            f'stroke="#8bb1c3"/>{_static_geography(region)}{"".join(dots)}</svg>')


def _depth_plot(events):
    items = [e for e in events if e["depth_km"] is not None]
    if not items:
        return '<p class="empty">No depths are available for this selection.</p>'
    min_lat, max_lat = min(e["latitude"] for e in items), max(e["latitude"] for e in items)
    min_lat = max(-90, math.floor(min_lat / 5) * 5)
    max_lat = min(90, math.ceil(max_lat / 5) * 5)
    if max_lat <= min_lat:
        min_lat, max_lat = max(-90, min_lat-1), min(90, max_lat+1)
    bottom = max(25, math.ceil(max(e["depth_km"] for e in items) / 25) * 25)
    top = min(0, math.floor(min(e["depth_km"] for e in items) / 5) * 5)
    def xp(value):
        return 51 + 493*(value-min_lat)/(max_lat-min_lat)
    def yp(value):
        return 15 + 124*(value-top)/(bottom-top)
    grid = []
    for tick in (top, (top+bottom)/2, bottom):
        y = yp(tick)
        grid.append(f'<path d="M51 {y:g}h493" stroke="#476070" stroke-dasharray="3 5"/>'
                    f'<text x="44" y="{y+4:g}" text-anchor="end">{tick:g}</text>')
    for tick in (min_lat, (min_lat+max_lat)/2, max_lat):
        grid.append(f'<text x="{xp(tick):.1f}" y="158" text-anchor="middle">{tick:g}°</text>')
    dots = []
    for e in items:
        dots.append(f'<circle cx="{xp(e["latitude"]):.2f}" cy="{yp(e["depth_km"]):.2f}" '
                    f'r="{max(2, _size(e["magnitude"])*.40):.1f}" fill="{PALETTE[_bucket(e["depth_km"])]}" '
                    f'opacity=".78"><title>{_escape(e["place"])} · {_label(e["depth_km"])} km</title></circle>')
    return (f'<svg class="section" viewBox="0 0 565 173" role="img" aria-label="Event latitude versus depth in '
            f'kilometres. Depth increases downwards. {len(items)} plotted events.">{"".join(grid)}'
            f'{"".join(dots)}</svg>')


def _rows(events, source):
    rows = []
    for e in events:
        name = _escape(e["place"] or e["id"])
        url = _source_link(e["url"], source)
        if url:
            name = f'<a href="{url}" target="_blank" rel="noopener noreferrer">{name}</a>'
        rows.append(f'<tr><td>{name}</td><td>{_escape(e["id"])}</td><td>{_label(e["magnitude"])}</td>'
                    f'<td>{_label(e["depth_km"])}</td><td>{_timestamp(e["time_utc"])}</td></tr>')
    return "".join(rows)


def observatory_page(snapshot, source="usgs", region="world", *, auto=True):
    """Render a complete read-only page. Source and camera are validated by the route."""
    label, area, homepage, _ = SOURCES[source]
    camera_label = CAMERAS[region][0]
    state = snapshot["state"]
    state_label = {"fresh": "Feed fetched", "stale": "Stale feed", "unavailable": "Feed unavailable"}[state]
    events = snapshot["events"]
    count = len(events)
    total = snapshot.get("total_count")
    coverage = f"{count:,} of {total:,} reports shown" if isinstance(total, int) and total > count else f"{count:,} reports shown"
    newest = _timestamp(snapshot.get("latest_event_at"))
    retrieved = _timestamp(snapshot.get("retrieved_at"))
    refreshed = _timestamp(snapshot.get("last_attempt_at"))
    largest = max((e for e in events if e["magnitude"] is not None), key=lambda e: e["magnitude"], default=None)
    deepest = max((e for e in events if e["depth_km"] is not None), key=lambda e: e["depth_km"], default=None)
    magnitude = "—" if largest is None else "M " + _label(largest["magnitude"])
    depth = "—" if deepest is None else _label(deepest["depth_km"]) + " km"

    source_tabs = "".join(
        f'<a href="{_link(key, default_region, auto)}" '
        f'aria-current="{"page" if key == source else "false"}">{_escape(name)} <span>{_escape(zone)}</span></a>'
        for key, (name, zone, _, default_region) in SOURCES.items())
    cameras = "".join(f'<a href="{_link(source, key, auto)}" '
                      f'aria-current="{"true" if key == region else "false"}">{name}</a>'
                      for key, (name, _, _) in CAMERAS.items())
    legend = "".join(f'<li><i class="dot d{i}"></i>{_escape(name)}</li>' for i, name in enumerate(DEPTH_LABELS))
    notice = ""
    if state in {"unavailable", "stale"}:
        notice = f'<p class="notice" role="status">{_escape(snapshot.get("message") or state_label)}. Last attempt: {refreshed}.</p>'
    if state == "unavailable":
        coverage = "No feed available"
    edition = snapshot.get("edition_date")
    published = snapshot.get("published_at")
    source_clock = (f'<dt>JMA edition</dt><dd>{_escape(edition)} JST</dd>' if edition else
                    (f'<dt>Feed generated</dt><dd>{_timestamp(published)}</dd>' if published else ""))
    scene_json = (json.dumps(globe_figure(events, region), ensure_ascii=True, separators=(",", ":"), allow_nan=False)
                  .replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e"))
    table = (f'<div class="table-scroll" tabindex="0" role="region" aria-label="Scrollable event catalogue"><table>'
             f'<caption class="sr">All {count} displayed source reports, in origin time order.</caption>'
             '<thead><tr><th scope="col">Location</th><th scope="col">Source ID</th><th scope="col">Magnitude</th>'
             '<th scope="col">Depth (km)</th><th scope="col">Origin (UTC)</th></tr></thead>'
             f'<tbody>{_rows(events, source)}</tbody></table></div>' if events else
             '<p class="empty">No event rows are available for this source response.</p>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Earthquake observatory · SZL Seismic Review</title>
<link rel="stylesheet" href="/assets/observatory.css"><script defer src="/assets/observatory.js"></script></head>
<body data-autorefresh="{int(auto)}">
<a class="skip" href="#main">Skip to observatory</a>
<header><div class="headinner"><a class="brand" href="/">SZL <span>Seismic Review</span></a>
<nav aria-label="Workspace"><a href="/#catalogue">Review desk</a><a href="/live" aria-current="page">Observatory</a></nav>
</div></header>
<main id="main">
<div class="title-row"><div><h1>Earthquake observatory</h1><p>Explore reported earthquakes by location, magnitude and depth.</p></div>
<a class="refresh" id="refresh-control" href="{_link(source, region, not auto)}">{'Pause auto-refresh' if auto else 'Enable auto-refresh'}</a></div>
<div class="sources" role="navigation" aria-label="Public catalogue">{source_tabs}</div>
<div id="readout">
{notice}
<div class="instrument"><section class="map-panel" aria-labelledby="globe-heading">
<div class="panel-top"><div><h2 id="globe-heading">Epicentre globe</h2><p class="subtle">Point size indicates magnitude. Colour indicates depth.</p></div>
<span class="state {state}">{state_label}</span></div>
<div class="globe-stage" id="globe-stage"><div id="static-globe">{_static_globe(events, region)}</div>
<canvas id="globe" hidden tabindex="0" role="img" aria-label="Rotatable earthquake globe. Use arrow keys to rotate, plus and minus to zoom, and Home to reset. The event register lists all reports."></canvas>
<div id="globe-tools" hidden aria-label="Globe controls"><button type="button" data-view="in" aria-label="Zoom in">+</button>
<button type="button" data-view="out" aria-label="Zoom out">−</button><button type="button" data-view="reset">Reset</button></div>
<output id="point-info" hidden></output></div>
<div class="camera-line"><span>Camera</span><nav aria-label="Globe orientation">{cameras}</nav></div>
<ul class="legend" aria-label="Depth legend">{legend}</ul></section>
<aside class="source-panel"><div class="panel-top"><div><h2>{_escape(label)} catalogue</h2><p class="subtle">{_escape(snapshot.get('scope') or area)}</p></div></div>
<p class="count">{coverage}</p><div class="metrics"><div><span>Largest reported</span><strong>{magnitude}</strong></div>
<div><span>Deepest reported</span><strong>{depth}</strong></div></div>
<dl><dt>Newest origin</dt><dd>{newest}</dd><dt>Data retrieved</dt><dd>{retrieved}</dd>{source_clock}</dl>
<a class="agency" href="{homepage}" target="_blank" rel="noopener noreferrer">Open {label} source ↗</a>
<p class="freshness" id="poll-status" aria-live="polite">{'Updates every five minutes while open.' if auto else 'Automatic updates paused.'}</p>
</aside></div>
<section class="section-panel" aria-labelledby="section-heading"><div><h2 id="section-heading">Depth by latitude</h2>
<p class="subtle">Origin depth increases downwards in kilometres. Latitude runs south to north.</p></div>{_depth_plot(events)}</section>
<section class="catalogue" aria-labelledby="register-heading"><div><h2 id="register-heading">Event register</h2>
<p>Agency reports are independent of the review desk’s human verdicts.</p></div>{table}</section>
<script type="application/json" id="globe-scene">{scene_json}</script></div></main>
<footer><span>SZL Holdings · Seismic Review</span><a href="https://www.naturalearthdata.com/">Coastlines: Natural Earth</a></footer>
</body></html>"""
