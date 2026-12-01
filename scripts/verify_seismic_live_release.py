"""Credential-free, GET-only acceptance of the deployed SZL earthquake Space.

python verify_seismic_live_release.py <40-char Git commit> [--out receipt.json]
Exit 0 requires a matching reported revision and three fresh, consistent sources.
"""
import argparse
import html
import json
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

HOST = "https://szlholdings-szl-seismic-review.hf.space"
REPO = "https://github.com/szl-holdings/szl-seismic-review"
SOURCES = ("usgs", "jma", "igp")


def require(condition, description):
    if not condition:
        raise ValueError(description)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read(path, media, accepted=(200,)):
    request = Request(HOST + path, method="GET", headers={"Accept": media, "Cache-Control": "no-cache",
                      "User-Agent": "SZL-Public-Seismic-Acceptance/1.0"})
    try:
        response = build_opener(NoRedirect()).open(request, timeout=35)
    except HTTPError as error:
        response = error
    with response:
        require(response.status in accepted, f"{path}: HTTP {response.status}")
        require(response.headers.get_content_type() == media, f"{path}: unexpected response type")
        buf = response.read(5_000_001)
        require(len(buf) <= 5_000_000, f"{path}: oversized reply")
        if path.startswith("/api/") or path.startswith("/live"):
            require("no-store" in response.headers.get("Cache-Control", "").lower(), f"{path}: cache policy")
        return response.status, json.loads(buf) if media == "application/json" else buf.decode()


def instant(value):
    require(isinstance(value, str) and value.endswith("Z"), "UTC instant missing")
    return datetime.fromisoformat(value[:-1]+"+00:00")


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def verify_source(source):
    code, snap = read("/api/live/"+source, "application/json", (200, 503))
    state = snap["state"]
    require(snap["source"] == source and state in ("fresh", "stale", "unavailable"), "source or state")
    require((code == 503) == (state == "unavailable"), "availability vs HTTP status")
    count, total, events = snap["count"], snap["total_count"], snap["events"]
    require(type(total) is int and type(count) is int and isinstance(events, list), "count or event types")
    require(count == len(events) and 0 <= count <= min(total, 600), "invalid visible/returned counts")
    require(len({e["id"] for e in events}) == count, "duplicate source row IDs")
    instant(snap["last_attempt_at"])
    if state == "unavailable":
        require(total == 0 and snap["retrieved_at"] is None, "unavailable source returned evidence")
    else:
        acquired = instant(snap["retrieved_at"])
        require((datetime.now(timezone.utc)-acquired).total_seconds() >= -120, "future retrieval timestamp")
        if source == "usgs":
            ts = instant(snap["published_at"])
            if state == "fresh":
                require(abs((acquired-ts).total_seconds()) <= 2*3600+60, "old USGS publication marked fresh")
        elif source == "jma":
            edition = date.fromisoformat(snap["edition_date"])
            if state == "fresh":
                from datetime import timedelta
                require(0 <= (acquired.astimezone(timezone(timedelta(hours=9))).date()-edition).days <= 4,
                        "old JMA edition marked fresh")
        else:
            require(snap["published_at"] is None and snap["selection_limit"] == 100 and total <= 100,
                    "IGP publication clock or query cap")
            require(snap["source_has_more"] is None or type(snap["source_has_more"]) is bool,
                    "IGP pagination flag")
            if state == "fresh" and events:
                age = (acquired-instant(snap["latest_event_at"])).total_seconds()
                require(-660 <= age <= 7*86400+60, "old IGP newest event marked fresh")
    for event in events:
        instant(event["time_utc"])
        require(finite(event["latitude"]) and abs(event["latitude"]) <= 90 and finite(event["longitude"])
                and abs(event["longitude"]) <= 180, "position")
        require(all(event[k] is None or finite(event[k]) for k in ("depth_km", "magnitude")), "measurement")
    times = [e["time_utc"] for e in events]
    require(times == sorted(times, reverse=True) and snap["latest_event_at"] == (times[0] if times else None),
            "origin order or latest origin")
    _, page = read("/live?source="+source+"&auto=false", "text/html")
    require(all(label in page for label in ("Earthquake observatory", "Epicentre globe", "Depth by latitude",
                                             "Event register", "Data retrieved", "Newest origin")), "page content")
    require(f'class="state {state}"' in page, "visible source state disagrees with API")
    require("application/json" in page and 'id="globe-scene"' in page and "<canvas" in page and "<svg" in page,
            "globe data, canvas or static fallback missing")
    if state != "fresh":
        require('role="status"' in page and html.escape(snap["message"]) in page, "staleness message")
    if state != "unavailable":
        require("reports shown" in page, "displayed-report count omitted")
        if source == "igp":
            require("latest 100 reported events" in page, "IGP catalogue scope omitted")
        elif source == "jma":
            require(snap["edition_date"] in page, "JMA edition missing from page")
        else:
            require("Feed generated" in page, "USGS generation field missing from page")
    return {"state": state, "status": code, "retrieved_at": snap["retrieved_at"],
            "latest_origin_utc": snap["latest_event_at"], "published_at": snap["published_at"],
            "edition_date": snap["edition_date"], "displayed": count, "source_rows_in_selection": total,
            "source_has_more": snap.get("source_has_more"), "message": snap["message"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_commit", type=str)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    require(re.fullmatch("[0-9a-f]{40}", args.expected_commit), "full lowercase expected Git commit required")
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "host": HOST,
              "expected_source": args.expected_commit, "sources": {}, "errors": []}
    try:
        _, build = read("/api/build-info", "application/json")
        result["build"] = build["build"]
        require(build["source_repository"] == REPO and build["build"] == {
            "state": "OBSERVED", "revision": args.expected_commit}, "deployed build revision mismatch")
        _, spec = read("/openapi.json", "application/json")
        for route in ("/live", "/api/live/{source}"):
            require(set(spec["paths"][route]) == {"get"}, f"{route}: unexpected OpenAPI operations")
        result["read_only_operations_verified"] = True
        _, entry = read("/live", "text/html")
        require("<h1>Earthquake observatory</h1>" in entry, "observatory entrypoint absent")
        with ThreadPoolExecutor(3) as pool:
            requests = {s: pool.submit(verify_source, s) for s in SOURCES}
            for source, future in requests.items():
                try:
                    result["sources"][source] = future.result()
                except Exception as error:
                    result["errors"].append(f"{source}: {error}")
    except Exception as error:
        result["errors"].append(str(error))
    result["verified_all_fresh"] = (not result["errors"] and len(result["sources"]) == 3 and
                                    all(r["state"] == "fresh" for r in result["sources"].values()))
    receipt = json.dumps(result, indent=2, ensure_ascii=True)
    print(receipt)
    if args.out:
        args.out.write_text(receipt+"\n", encoding="utf-8")
    return 0 if result["verified_all_fresh"] else 1


if __name__ == "__main__":
    sys.exit(main())
