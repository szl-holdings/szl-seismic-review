"""Read-only public earthquake feeds. Each source has its own cache and scope."""

import html
import http.client
import json
import math
import re
import time
from datetime import datetime, timedelta, timezone
from threading import Lock
from urllib.parse import quote, urlencode, urlsplit

UTC = timezone.utc
JST = timezone(timedelta(hours=9))
USGS_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson"
JMA_BASE = "https://www.data.jma.go.jp/eqev/data/daily_map/"
IGP_LAYER = "https://ide.igp.gob.pe/arcgis/rest/services/monitoreocensis/SismosReportados/MapServer/0"
MAX_EVENTS = 600
MAX_BYTES = 5_000_000
SOURCES = {
    "usgs": ("USGS ComCat", "Worldwide · M2.5+ feed · past seven days",
             "https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php", 120),
    "jma": ("Japan Meteorological Agency", "Japan and vicinity · latest provisional daily list (JST)",
            JMA_BASE + "index.html", 1_800),
    "igp": ("Instituto Geofísico del Perú / CENSIS", "Peru · latest 100 reported events",
            IGP_LAYER, 600),
}


def download_https(url, allowed_hosts, *, timeout=4, max_seconds=9):
    """Fetch a bounded response from an explicitly admitted HTTPS host without redirects."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in allowed_hosts:
        raise ValueError("Unexpected catalogue host")
    target = parts.path + ("?" + parts.query if parts.query else "")
    deadline = time.monotonic() + max_seconds
    connection = http.client.HTTPSConnection(parts.netloc, timeout=timeout)
    try:
        connection.request("GET", target, headers={"User-Agent": "SZL-Seismic-Review/1.0"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Unexpected catalogue response")
        data = bytearray()
        while len(data) <= MAX_BYTES and time.monotonic() < deadline:
            chunk = response.read1(min(65536, MAX_BYTES + 1 - len(data)))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
        raise ValueError("Catalogue response exceeded time or size limit")
    finally:
        connection.close()


def _download(url):
    return download_https(url, {"earthquake.usgs.gov", "www.data.jma.go.jp", "ide.igp.gob.pe"})


def _iso(moment):
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _epoch_ms(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Invalid agency time")
    return datetime.fromtimestamp(value / 1000, UTC)


def _number(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid agency measurement")
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("Invalid agency measurement")
    return n


def _event(identifier, origin, latitude, longitude, depth, magnitude, place, url, magnitude_type=None):
    lat, lon = _number(latitude), _number(longitude)
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid agency coordinates")
    return {"id": identifier, "time_utc": _iso(origin), "latitude": lat, "longitude": lon,
            "depth_km": _number(depth), "magnitude": _number(magnitude),
            "magnitude_type": magnitude_type, "place": str(place or "")[:300], "url": url}


def _features(data):
    payload = json.loads(data)
    if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise ValueError("Invalid agency collection")
    return payload, payload["features"]


def _usgs(read, now):
    data, features = _features(read(USGS_URL))
    generated = _epoch_ms(data["metadata"]["generated"])
    events = []
    for row in features:
        props = row["properties"]
        if props["type"] != "earthquake":
            continue
        event_id = row["id"]
        if not isinstance(event_id, str) or not event_id:
            raise ValueError("Missing USGS identifier")
        lon, lat, depth = row["geometry"]["coordinates"]
        events.append(_event("usgs:" + event_id, _epoch_ms(props["time"]), lat, lon, depth,
                             props["mag"], props["place"],
                             "https://earthquake.usgs.gov/earthquakes/eventpage/" + quote(event_id, safe=""),
                             props.get("magType")))
    warning = "USGS publication time falls outside two hours of the retrieval." if abs(now - generated) > timedelta(hours=2) else None
    return events, {"published_at": _iso(generated)}, warning


_JMA_ROW = re.compile(
    r"\s*(\d{4})\s+(\d{1,2})\s+(\d{1,2})\s+(\d{2}):(\d{2})\s+([\d.]+)\s+"
    r"(\d+)°\s*([\d.]+)'([NS])\s+(\d+)°\s*([\d.]+)'([EW])\s+"
    r"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?|-)\s+(.+?)\s*"
)


def _jma(read, now):
    index = read(JMA_BASE + "index.html").decode("utf-8")
    dates = re.findall(r"""href\s*=\s*["'](\d{8})\.html["']""", index, re.I)
    if not dates:
        raise ValueError("JMA daily index unavailable")
    edition = max(dates)
    day = datetime.strptime(edition, "%Y%m%d").date()
    source = JMA_BASE + edition + ".html"
    page = html.unescape(re.sub(r"<[^>]*>", " ", read(source).decode("utf-8")))
    events = []
    for line in page.splitlines():
        if not re.match(r"^\s*\d{4}\s+\d{1,2}\s+\d{1,2}\s+\d{2}:", line):
            continue
        match = _JMA_ROW.fullmatch(line)
        if not match:
            raise ValueError("Unrecognized JMA daily record")
        year, month, d, h, minute, sec, ld, lm, ns, gd, gm, ew, depth, mag, place = match.groups()
        origin = datetime(*map(int, (year, month, d, h, minute)), tzinfo=JST) + timedelta(seconds=float(sec))
        if origin.date() != day:
            raise ValueError("JMA daily list date mismatch")
        lat = round((int(ld) + float(lm) / 60) * (1 if ns == "N" else -1), 6)
        lon = round((int(gd) + float(gm) / 60) * (1 if ew == "E" else -1), 6)
        # The agency publishes dated rows without persistent event identifiers.
        events.append(_event(f"jma:{edition}:{len(events)+1}", origin, lat, lon, depth,
                             None if mag == "-" else mag, place, source))
    if not events:
        raise ValueError("No dated rows in JMA daily list")
    age_days = (now.astimezone(JST).date() - day).days
    warning = "JMA edition falls outside the last four days (JST)." if age_days < 0 or age_days > 4 else None
    return events, {"edition_date": day.isoformat()}, warning


def _igp(read, now):
    query = urlencode({"where": "fechaevento IS NOT NULL AND code IS NOT NULL",
                       "outFields": "objectid,code,fechaevento,magnitud,prof,ref",
                       "orderByFields": "fechaevento DESC,objectid DESC", "resultRecordCount": 100,
                       "returnGeometry": "true", "outSR": 4326, "f": "geojson"})
    data, features = _features(read(IGP_LAYER + "/query?" + query))
    if len(features) > 100:
        raise ValueError("IGP query limit was not applied")
    events = []
    for row in features:
        props = row["properties"]
        code = str(props["code"])
        match = re.fullmatch(r"(\d{4})-(\d{1,6})", code)
        link = IGP_LAYER
        if match:
            year, sequence = match.groups()
            link = f"https://ultimosismo.igp.gob.pe/evento/{year}-{int(sequence):04d}"
        lon, lat = row["geometry"]["coordinates"][:2]
        event = _event("igp:" + str(props["objectid"]), _epoch_ms(props["fechaevento"]), lat, lon,
                       props.get("prof"), props.get("magnitud"), props.get("ref"), link)
        event["agency_report_code"] = code
        events.append(event)
    # The timestamp on each row is an origin time. IGP supplies no edition timestamp.
    warning = None
    if events:
        newest_origin = max(_epoch_ms(row["properties"]["fechaevento"]) for row in features)
        if now - newest_origin > timedelta(days=7):
            warning = "The most recent reported origin is over seven days old. IGP supplies no publication time."
        elif newest_origin - now > timedelta(minutes=10):
            warning = "The newest IGP origin time is in the future."
    return events, {"selection_limit": 100, "source_has_more": data.get("exceededTransferLimit")}, warning


_PARSERS = {"usgs": _usgs, "jma": _jma, "igp": _igp}


class CatalogueCache:
    """Each source refreshes independently, at most once per interval per worker."""

    sources = SOURCES
    parsers = _PARSERS

    def __init__(self, read=_download, clock=time.monotonic, utcnow=None):
        self.read = read
        self.clock = clock
        self.utcnow = utcnow or (lambda: datetime.now(UTC))
        self.locks = {source: Lock() for source in self.sources}
        self.next_attempt = {}
        self.last_good = {}
        self.replies = {}

    def get(self, source):
        if source not in self.sources:
            raise ValueError("Unknown catalogue")
        label, scope, url, ttl = self.sources[source]
        with self.locks[source]:
            if self.clock() < self.next_attempt.get(source, float("-inf")):
                return self.replies[source]
            now = self.utcnow()
            stamp = _iso(now)
            base = {"source": source, "label": label, "scope": scope, "source_url": url,
                    "retrieved_at": None, "published_at": None, "edition_date": None, "latest_event_at": None,
                    "last_attempt_at": stamp, "count": 0, "total_count": 0, "events": []}
            try:
                events, metadata, warning = self.parsers[source](self.read, now)
                if len({r["id"] for r in events}) != len(events):
                    raise ValueError("Duplicate source record")
                events.sort(key=lambda r: r["time_utc"], reverse=True)
                visible = events[:MAX_EVENTS]
                result = {**base, **metadata, "state": "stale" if warning else "fresh",
                          "message": warning or metadata.get("message") or "Agency catalogue retrieved.",
                          "retrieved_at": _iso(self.utcnow()), "count": len(visible), "total_count": metadata.get("total_count", len(events)),
                          "latest_event_at": events[0]["time_utc"] if events else None, "events": visible}
                self.last_good[source] = (self.clock(), result)
            except (OSError, http.client.HTTPException, ValueError, OverflowError, KeyError, TypeError,
                    IndexError, AttributeError):
                ttl = 60
                previous = self.last_good.get(source)
                if previous and self.clock() - previous[0] < 86_400:
                    result = {**previous[1], "state": "stale", "message": "Refresh failed; showing last retrieval.",
                              "last_attempt_at": stamp}
                else:
                    result = {**base, "state": "unavailable", "message": "Agency feed is unavailable."}
            self.next_attempt[source] = self.clock() + ttl
            self.replies[source] = result
            return result


live_catalogue = CatalogueCache().get
