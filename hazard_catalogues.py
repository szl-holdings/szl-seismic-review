"""Read-only, geographically selective public natural-hazard catalogues."""

import json
import re
import time
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urlsplit
from xml.etree import ElementTree

if __package__:
    from .live_catalogues import MAX_EVENTS, UTC, CatalogueCache, _iso, _number, download_https
else:
    from live_catalogues import MAX_EVENTS, UTC, CatalogueCache, _iso, _number, download_https


EONET_URL = "https://eonet.gsfc.nasa.gov/api/v3/events?status=open&days=30&limit=300"
GDACS_URL = "https://www.gdacs.org/xml/rss_7d.xml"
_FEED_PATHS = {
    "eonet.gsfc.nasa.gov": "/api/v3/events",
    "www.gdacs.org": "/xml/rss_7d.xml",
    "goadmin.ifrc.org": "/api/v2/event/",
}
SOURCES = {
    "eonet": ("NASA EONET", "Open curated natural events in NASA's past-30-day query, up to 300 records.",
              "https://eonet.gsfc.nasa.gov/docs/v3", 900),
    "gdacs": ("Global Disaster Alert and Coordination System (GDACS)",
              "Worldwide GDACS reports in the last-week feed. One latest report per GDACS event.",
              "https://www.gdacs.org/feed_reference.aspx", 360),
    "ifrc": ("IFRC GO", "Natural-hazard emergencies with a reported start in the past 30 days (UTC). "
             "Latest 100 agency records screened.", "https://go.ifrc.org/emergencies", 900),
}
_SELECTION_LIMIT = {"eonet": 300, "gdacs": None, "ifrc": 100}
_NASA_CATEGORIES = {
    "drought": "Drought", "dustHaze": "Dust and haze", "earthquakes": "Earthquake",
    "floods": "Flood", "landslides": "Landslide", "seaLakeIce": "Sea and lake ice",
    "severeStorms": "Severe storm", "snow": "Snow", "tempExtremes": "Temperature extreme",
    "volcanoes": "Volcano", "waterColor": "Water color", "wildfires": "Wildfire",
}
_GDACS_CATEGORIES = {"DR": "Drought", "EQ": "Earthquake", "FL": "Flood", "TC": "Tropical cyclone",
                     "TS": "Tsunami", "VO": "Volcano", "WF": "Wildfire"}
_G = "{http://www.gdacs.org}"
_GEORSS = "{http://www.georss.org/georss}"
_GEO = "{http://www.w3.org/2003/01/geo/wgs84_pos#}"


def _download(url):
    parts = urlsplit(url)
    if parts.netloc not in _FEED_PATHS or parts.path != _FEED_PATHS[parts.netloc]:
        raise ValueError("Unexpected public feed")
    return download_https(url, _FEED_PATHS, timeout=7, max_seconds=14)


def _coordinates(lat, lon):
    latitude, longitude = _number(lat), _number(lon)
    if latitude is None or longitude is None or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Invalid report coordinates")
    return latitude, longitude


def _title(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing source title")
    return value.strip()[:500]


def _nasa_stamp(geometry):
    stamp = datetime.fromisoformat(geometry["date"].replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("Missing EONET observation timezone")
    return stamp.astimezone(UTC)


def _nasa_location(geometry):
    coords = geometry.get("coordinates")
    if not coords:
        return None, None, "No reported coordinates"
    if geometry.get("type") == "Point":
        lon, lat = coords[:2]
        latitude, longitude = _coordinates(lat, lon)
        return latitude, longitude, "Latest dated EONET observation point"
    if geometry.get("type") == "Polygon":
        # A supplied exterior vertex lies on the boundary even for concave or dateline-crossing areas.
        lon, lat = coords[0][0][:2]
        latitude, longitude = _coordinates(lat, lon)
        return latitude, longitude, "Approximate marker at the first exterior polygon vertex"
    return None, None, "Geometry type has no supported map marker"


def _eonet(read, now):
    rows = json.loads(read(EONET_URL))["events"]
    if not isinstance(rows, list) or len(rows) > _SELECTION_LIMIT["eonet"]:
        raise ValueError("Invalid EONET batch")
    events = []
    undated_count = 0
    for row in rows:
        if row["closed"] is not None:
            raise ValueError("Closed record in EONET open-event feed")
        categories = list(dict.fromkeys(_NASA_CATEGORIES[c["id"]] for c in row["categories"]
                                        if c["id"] in _NASA_CATEGORIES))
        if not categories:
            continue  # EONET also publishes manmade and unclassified events.
        key = row["id"]
        if not re.fullmatch(r"EONET_\d+", key, flags=re.ASCII):
            raise ValueError("Invalid EONET identifier")
        geometries = row.get("geometry") or []
        if not isinstance(geometries, list):
            raise ValueError("Invalid EONET geometry list")
        dated = [observation for observation in geometries if observation.get("date")]
        if not dated:
            undated_count += 1
            continue
        geometry = max(dated, key=_nasa_stamp)
        lat, lon, basis = _nasa_location(geometry)
        events.append({"source": "eonet", "id": "eonet:" + key, "title": _title(row["title"]),
                       "category": categories[0], "categories": categories,
                       "time_utc": _iso(_nasa_stamp(geometry)), "time_basis": "Latest dated geometry observation",
                       "latitude": lat, "longitude": lon, "location_basis": basis,
                       "country": None, "countries": [], "alert_level": None,
                       "url": "https://eonet.gsfc.nasa.gov/api/v3/events/" + key})
    warning = None
    if events:
        newest = datetime.fromisoformat(max(row["time_utc"] for row in events))
        if newest > now + timedelta(hours=24) or now - newest > timedelta(days=31):
            warning = "The newest NASA observation falls outside the requested period."
    message = None
    if undated_count:
        message = f"Excluded {undated_count} NASA natural-event record(s) without a dated observation."
        if not events:
            warning = message
    return events, {"total_count": len(rows), "unique_count": len(events), "undated_count": undated_count,
                    "message": message, "excluded_count": len(rows) - len(events),
                    "source_has_more": None if len(rows) == _SELECTION_LIMIT["eonet"] else False}, warning


class _FeedTree(ElementTree.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("Document declarations are not allowed in this feed")


def _rss_stamp(value):
    result = parsedate_to_datetime(value or "")
    if result.utcoffset() is None:
        raise ValueError("Missing timezone in GDACS report")
    return result.astimezone(UTC)


def _gdacs_location(item):
    point = item.findtext(_GEORSS + "point")
    if point and point.strip():
        lat, lon = point.split()
    else:
        lat = item.findtext(_GEO + "Point/" + _GEO + "lat")
        lon = item.findtext(_GEO + "Point/" + _GEO + "long")
        if lat is None and lon is None:
            return None, None, "No reported coordinates"
    latitude, longitude = _coordinates(lat, lon)
    return latitude, longitude, "GDACS representative point for the reported event"


# ISO country/territory names whose internal comma also occurs in GDACS's free-text lists.
# Comparing prefixes preserves truncated source labels such as "Saint Helena, Ascension and Tris".
_COMPOUND_COUNTRIES = tuple(name.casefold() for name in (
    "Bonaire, Sint Eustatius and Saba", "Bolivia, Plurinational State of", "Congo, Republic of",
    "Congo, Democratic Republic of the", "Congo, The Democratic Republic of the", "Micronesia, Federated States of",
    "Iran, Islamic Republic of", "Korea, Republic of", "Korea, Democratic People's Republic of",
    "Moldova, Republic of", "Palestine, State of", "Saint Helena, Ascension and Tristan da Cunha",
    "Taiwan, Province of China", "Tanzania, United Republic of", "Venezuela, Bolivarian Republic of",
    "Virgin Islands, British", "Virgin Islands, U.S.",
))


def _gdacs_countries(place, iso3, kind):
    if not place or not iso3:
        return []
    if kind == "EQ":  # Earthquake regions such as "Rat Islands, Aleutian Islands" are free text.
        return [place]
    countries = []
    for token in (part.strip() for part in place.split(",")):
        if not token:
            continue
        if countries:
            combined = countries[-1] + ", " + token
            if any(name.startswith(combined.casefold()) for name in _COMPOUND_COUNTRIES):
                countries[-1] = combined
                continue
        countries.append(token)
    return countries


def _gdacs_event(item):
    kind, key = item.findtext(_G + "eventtype"), item.findtext(_G + "eventid")
    if kind not in _GDACS_CATEGORIES or not re.fullmatch(r"[0-9]+", key or ""):
        raise ValueError("Unknown GDACS event type or identifier")
    episode_id = item.findtext(_G + "episodeid")
    query = {"eventtype": kind, "eventid": key}
    if episode_id:
        if not re.fullmatch(r"[0-9]+", episode_id):
            raise ValueError("Invalid GDACS episode identifier")
        query["episodeid"] = episode_id
    modified = item.findtext(_G + "datemodified")
    when = _rss_stamp(modified or item.findtext("pubDate"))
    lat, lon, basis = _gdacs_location(item)
    place = (item.findtext(_G + "country") or "").strip() or None
    countries = _gdacs_countries(place, item.findtext(_G + "iso3"), kind)
    level = (item.findtext(_G + "alertlevel") or "").strip() or None
    category = _GDACS_CATEGORIES[kind]
    return {"source": "gdacs", "id": "gdacs:" + kind + ":" + key, "episode_id": episode_id,
            "title": _title(item.findtext("title")), "category": category, "categories": [category],
            "time_utc": _iso(when), "time_basis": "Report modified" if modified else "Report published",
            "latitude": lat, "longitude": lon, "location_basis": basis,
            "country": place, "countries": countries, "alert_level": level,
            "url": "https://www.gdacs.org/report.aspx?" + urlencode(query)}


def _gdacs(read, now):
    try:
        root = ElementTree.fromstring(read(GDACS_URL), parser=ElementTree.XMLParser(target=_FeedTree()))
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid GDACS XML") from exc
    channel = root.find("channel")
    if root.tag != "rss" or channel is None or not channel.findtext("title"):
        raise ValueError("Invalid GDACS channel")
    published = _rss_stamp(channel.findtext("pubDate"))
    items = channel.findall("item")
    latest = {}
    for item in items:
        row = _gdacs_event(item)
        previous = latest.get(row["id"])
        if previous is None or (row["time_utc"], int(row["episode_id"] or 0)) > (
                previous["time_utc"], int(previous["episode_id"] or 0)):
            latest[row["id"]] = row
    warning = None
    if now - published > timedelta(hours=6) or published - now > timedelta(minutes=15):
        warning = "The GDACS feed publication time falls outside its expected refresh interval."
    return list(latest.values()), {"total_count": len(items), "unique_count": len(latest),
                                   "published_at": _iso(published), "source_has_more": None}, warning


def _ifrc(read, now):
    if __package__:
        from .hazard_ifrc import fetch_ifrc
    else:
        from hazard_ifrc import fetch_ifrc
    return fetch_ifrc(read, now)


class HazardCatalogueCache(CatalogueCache):
    """Independent per-provider caching with the existing short retry and one-day cache expiry."""

    sources = SOURCES
    parsers = {"eonet": _eonet, "gdacs": _gdacs, "ifrc": _ifrc}

    def __init__(self, read=_download, clock=time.monotonic, utcnow=None):
        super().__init__(read, clock, utcnow)

    def get(self, source):
        snapshot = super().get(source)
        return {"source_has_more": None, "unique_count": snapshot["count"], **snapshot,
                "selection_limit": _SELECTION_LIMIT[source], "display_limit": MAX_EVENTS,
                "mapped_count": sum(row["latitude"] is not None for row in snapshot["events"])}


hazard_catalogue = HazardCatalogueCache().get
