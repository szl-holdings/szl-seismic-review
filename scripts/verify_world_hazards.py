"""Verify the global hazard observatory over its public, read-only routes.

python scripts/verify_world_hazards.py BASE_URL [--sha GIT_SHA] [--out receipt.json]
A successful release requires all three sources to be fresh. A validated fresh
selection can contain zero reports. Receipt counts are separate for each source.
"""
import argparse
import json
import math
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SPACE = "szlholdings-szl-seismic-review.hf.space"
REPO = "https://github.com/szl-holdings/szl-seismic-review"
SOURCES = {
    "eonet": {"eonet.gsfc.nasa.gov"},
    "gdacs": {"www.gdacs.org", "gdacs.org", "data.gdacs.org"},
    "ifrc": {"go.ifrc.org", "goadmin.ifrc.org"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def base_url(value):
    url = urlsplit(value)
    require(url.path in ("", "/") and not url.username and not url.password and
            not url.query and not url.fragment, "Supply the Space or a local origin")
    public = url.hostname == SPACE and url.scheme == "https" and url.port in (None, 443)
    local = url.hostname in {"127.0.0.1", "::1", "localhost"} and url.scheme in {"http", "https"}
    require(public or local, "Origin must be the public observatory or a local server")
    return value.rstrip("/")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read(origin, path, media, permit_unavailable=False):
    request = Request(origin + path, headers={"Accept": media, "Cache-Control": "no-cache",
                                             "User-Agent": "SZL-World-Hazards-Verification/1"})
    try:
        response = build_opener(NoRedirect()).open(request, timeout=40)
    except HTTPError as exc:
        response = exc
    with response:
        code = response.status
        require(code == 200 or (permit_unavailable and code == 503), f"{path} returned HTTP {code}")
        require(response.headers.get_content_type() == media, f"{path} content type")
        body = response.read(6_000_001)
        require(len(body) <= 6_000_000, f"{path} oversized")
        return code, json.loads(body) if media == "application/json" else body.decode("utf-8")


def utc(text):
    require(isinstance(text, str), "Missing timestamp")
    date = datetime.fromisoformat(text.replace("Z", "+00:00"))
    require(date.utcoffset() is not None and date.utcoffset().total_seconds() == 0, "Expected UTC timestamp")
    return date


def agency_url(value, hosts):
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    return (parts.scheme == "https" and parts.hostname in hosts and parts.port in (None, 443)
            and parts.username is None and parts.password is None)


class HazardPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.headings = []
        self.links = []
        self.rows = []
        self.states = {}
        self.retrievals = {}
        self.scene_chunks = []
        self.in_scene = False
        self.ids = set()
        self.current_heading = None

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag in {"h1", "h2"}:
            self.current_heading = []
        if tag == "a" and attr.get("href"):
            self.links.append(attr["href"])
        if attr.get("id"):
            self.ids.add(attr["id"])
        if tag == "script" and attr.get("id") == "globe-scene":
            self.in_scene = True
        if "data-source-status" in attr:
            self.retrievals[attr["data-source-status"]] = attr.get("data-retrieved-at")
            self.states[attr["data-source-status"]] = attr.get("data-state")
        if tag == "tr" and "data-source" in attr:
            self.rows.append((attr["data-source"], attr.get("data-event-id")))

    def handle_data(self, value):
        if self.in_scene:
            self.scene_chunks.append(value)
        if self.current_heading is not None:
            self.current_heading.append(value)

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_scene = False
        if tag in {"h1", "h2"} and self.current_heading is not None:
            self.headings.append(" ".join("".join(self.current_heading).split()))
            self.current_heading = None


def check_snapshot(source, code, snap):
    require(snap["source"] == source and agency_url(snap["source_url"], SOURCES[source]), "Source provenance")
    require(isinstance(snap["scope"], str) and snap["scope"].strip(), "Scope")
    state = snap["state"]
    require(state in {"fresh", "stale", "unavailable"} and (code == 503) == (state == "unavailable"),
            "Status and state disagree")
    events = snap["events"]
    count, unique, total, mapped = (snap[k] for k in ("count", "unique_count", "total_count", "mapped_count"))
    require(isinstance(events, list) and all(type(n) is int for n in (count, unique, total, mapped)), "Record counts")
    require(0 <= mapped <= count == len(events) and count <= unique <= total, "Record count mismatch")
    limit = snap["selection_limit"]
    require(limit is None or (type(limit) is int and limit > 0), "Invalid selection limit")
    require(type(snap["display_limit"]) is int and count <= snap["display_limit"], "Display limit")
    attempt = utc(snap["last_attempt_at"])
    now = datetime.now(timezone.utc)
    require((attempt - now).total_seconds() <= 300, "Future retrieval attempt")
    if state == "unavailable":
        require(count == 0 and snap["retrieved_at"] is None, "Unavailable with invented records or retrieval")
    else:
        acquired = utc(snap["retrieved_at"])
        require((acquired - now).total_seconds() <= 300, "Future successful retrieval")
    row_ids = set()
    dates = []
    location_count = 0
    categories = set()
    countries = set()
    countryless = 0
    for row in events:
        rid = row["id"]
        require(row["source"] == source and isinstance(rid, str) and rid.startswith(source + ":")
                and rid not in row_ids, "Duplicate or unattributed row ID")
        row_ids.add(rid)
        require(isinstance(row["title"], str) and row["title"].strip(), "Missing record title")
        require(isinstance(row["category"], str) and row["category"].strip(), "Missing category")
        categories.add(row["category"])
        names = row["countries"]
        require(isinstance(names, list) and all(isinstance(n, str) and n.strip() for n in names), "Country list")
        require(row["country"] is None or (isinstance(row["country"], str) and row["country"].strip()),
                "Country name")
        countries.update(names)
        # The agency's free-text location can name an offshore region.
        if not names:
            countryless += 1
        require(agency_url(row["url"], SOURCES[source]), "Unexpected record URL")
        dates.append(utc(row["time_utc"]))
        latitude, longitude = row["latitude"], row["longitude"]
        if latitude is not None or longitude is not None:
            require(all(type(n) in (int, float) and math.isfinite(n) for n in (latitude, longitude))
                    and abs(latitude) <= 90 and abs(longitude) <= 180, "Invalid coordinate pair")
            location_count += 1
        require(isinstance(row["location_basis"], str) and row["location_basis"].strip(), "Missing location basis")
        require(source != "ifrc" or latitude is None, "Country-level IFRC report has an invented map position")
        require(source != "eonet" or row["alert_level"] is None, "EONET observation given an alert level")
    require(location_count == mapped, "Map point count disagrees with returned rows")
    newest = snap["latest_event_at"]
    require(utc(newest) == max(dates) if dates else newest is None, "Newest event disagrees with returned dates")
    return {"state": state, "scope": snap["scope"], "source_url": snap["source_url"],
            "selection_limit": limit, "display_limit": snap["display_limit"],
            "retrieved_at": snap["retrieved_at"], "latest_event_at": newest, "total_count": total,
            "unique_count": unique, "displayed": count, "mapped": mapped, "without_coordinates": count - mapped,
            "categories": sorted(categories), "reported_countries": sorted(countries),
            "without_reported_country": countryless}


def verify_page(origin):
    _, html = read(origin, "/hazards", "text/html")
    page = HazardPage()
    page.feed(html)
    for title in ("Global hazard observatory", "Reported locations", "Source coverage", "Event register"):
        require(title in page.headings, f"Missing page section {title}")
    require({"globe-scene", "globe", "static-globe"} <= page.ids, "Missing globe or fallback")
    require(any(urlsplit(link).path == "/live" for link in page.links), "Earthquake observatory link missing")
    require(set(page.states) == set(SOURCES), "Source labels missing from page")
    require(all(state in {"fresh", "stale", "unavailable"} for state in page.states.values()), "Page state")
    require(all(source in SOURCES and isinstance(rid, str) and rid.startswith(source + ":")
                for source, rid in page.rows), "Unattributed visible report")
    require(len(set(page.rows)) == len(page.rows), "Repeated source record on page")
    require(all(any(parse_qs(urlsplit(link).query).get("source") == [source] for link in page.links)
                for source in SOURCES) or "<select" in html, "Source selectors missing")
    scene = json.loads("".join(page.scene_chunks))
    require(isinstance(scene.get("points"), list), "Invalid public globe scene")
    return page, {"source_states": page.states, "rendered_rows": len(page.rows), "map_points": len(scene["points"])}


def reference(row):
    source, ident = row["source"], row["id"]
    require(source in SOURCES and isinstance(ident, str) and ident.startswith(source + ":"), "Invalid index reference")
    return source, ident


def check_places(origin, snapshots):
    code, data = read(origin, "/api/hazard-places", "application/json", True)
    meta = data["sources"]
    require(set(meta) == set(SOURCES), "Place index source coverage")
    states = {k: v["state"] for k, v in meta.items()}
    require(all(s in {"fresh", "stale", "unavailable"} for s in states.values()) and
            (code == 503) == all(s == "unavailable" for s in states.values()), "Place index availability")
    records = data["reports"]
    refs = {reference(row) for row in records}
    require(type(data["report_count"]) is int and len(refs) == len(records) == data["report_count"],
            "Place index report count or duplicates")
    groups = defaultdict(set)
    countryless = set()
    for row in records:
        key = reference(row)
        names = row["countries"]
        require(isinstance(names, list) and all(isinstance(n, str) and n.strip() for n in names), "Index country names")
        for name in names:
            groups[name].add(key)
        if not names:
            countryless.add(key)
    places = data["places"]
    require(type(data["reported_place_count"]) is int and len(places) == len(groups) == data["reported_place_count"],
            "Index place count")
    require({p["name"] for p in places} == set(groups), "Source-reported place names differ")
    for place in places:
        rows = place["reports"]
        require(len(rows) == len(groups[place["name"]]) and {reference(r) for r in rows} == groups[place["name"]],
                "Reported-place associations disagree with source records")
    unassigned = data["reports_without_reported_country"]
    require(len(unassigned) == len(countryless) and {reference(r) for r in unassigned} == countryless,
            "Missing or duplicated unassigned report")
    for provider, snap in snapshots.items():
        status = meta[provider]
        if status["retrieved_at"] != snap["retrieved_at"]:
            continue
        rows = {r["id"]: r for r in records if r["source"] == provider}
        require(set(rows) == {e["id"] for e in snap["events"]}, "Index and API report IDs differ")
        for event in snap["events"]:
            indexed = rows[event["id"]]
            require(indexed["countries"] == list(dict.fromkeys(event["countries"])) and
                    all(indexed[k] == event[k] for k in ("latitude", "longitude", "url", "title", "category")),
                    "Index geography or source metadata differs from agency API")
    return {"reported_place_count": len(places), "report_count": len(records),
            "reports_without_reported_country": len(unassigned), "source_states": states}


def verify(origin, expected_sha=None):
    receipt = {"checked_at": datetime.now(timezone.utc).isoformat(), "origin": origin,
               "sources": {}, "errors": []}
    try:
        if expected_sha:
            require(re.fullmatch("[0-9a-f]{40}", expected_sha), "Revision must be a full Git SHA")
            _, build = read(origin, "/api/build-info", "application/json")
            require(build["build"] == {"state": "OBSERVED", "revision": expected_sha} and build.get("source_repository") == REPO,
                    "Hosted revision or repository differs from release")
            receipt["revision"] = expected_sha
        _, spec = read(origin, "/openapi.json", "application/json")
        for path in ("/hazards", "/api/hazards/{source}", "/api/hazard-places"):
            require(set(spec["paths"][path]) == {"get"}, f"Expected a read-only route for {path}")
        page, receipt["page"] = verify_page(origin)
        aligned = set()
        snapshots = {}
        with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
            futures = {source: pool.submit(read, origin, "/api/hazards/" + source,
                                           "application/json", True) for source in SOURCES}
            for source, future in futures.items():
                try:
                    code, snap = future.result()
                    receipt["sources"][source] = check_snapshot(source, code, snap)
                    snapshots[source] = snap
                    if snap["retrieved_at"] and page.retrievals.get(source) == snap["retrieved_at"]:
                        aligned.add(source)
                        shown = {rid for provider, rid in page.rows if provider == source}
                        require(shown == {row["id"] for row in snap["events"]}, "Rendered register IDs disagree with API")
                except Exception as exc:
                    receipt["errors"].append(f"{source}: {exc}")
        receipt["places_index"] = check_places(origin, snapshots)
        receipt["page"]["matched_snapshot_sources"] = sorted(aligned)
        if len(aligned) == len(SOURCES) and not receipt["errors"]:
            require(receipt["page"]["map_points"] == sum(s["mapped"] for s in receipt["sources"].values()),
                    "Rendered map point count differs from API")
    except Exception as exc:
        receipt["errors"].append(str(exc))
    receipt["verified_all_fresh"] = (not receipt["errors"] and set(receipt["sources"]) == set(SOURCES) and
                                     all(v["state"] == "fresh" for v in receipt["sources"].values()) and
                                     all(v == "fresh" for v in receipt["page"]["source_states"].values()) and
                                     all(v == "fresh" for v in receipt["places_index"]["source_states"].values()))
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=base_url)
    parser.add_argument("expected_revision", nargs="?")
    parser.add_argument("--sha")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.sha and args.expected_revision and args.sha != args.expected_revision:
        parser.error("Received two different expected revisions")
    result = verify(args.base, args.sha or args.expected_revision)
    output = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output + "\n", encoding="utf-8")
    print(output)
    raise SystemExit(0 if result["verified_all_fresh"] else 1)
