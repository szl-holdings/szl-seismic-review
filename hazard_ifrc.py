"""Expose only public natural-hazard fields from the IFRC GO emergencies API."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

ENDPOINT = "https://goadmin.ifrc.org/api/v2/event/"
LIMIT = 100
# IFRC's general Fire category also includes structural and industrial fires.
HAZARDS = {
    "cold wave": "Cold wave",
    "cyclone": "Tropical cyclone",
    "drought": "Drought",
    "earthquake": "Earthquake",
    "flood": "Flood",
    "heat wave": "Heat wave",
    "insect infestation": "Insect infestation",
    "landslide": "Landslide",
    "pluvial/flash flood": "Flood",
    "storm surge": "Storm surge",
    "tsunami": "Tsunami",
    "volcanic eruption": "Volcano",
}


def _time(value):
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(timezone.utc) if moment.tzinfo else None


def _country_names(entities):
    if not isinstance(entities, list):
        return []
    names = []
    for item in entities:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            cleaned = item["name"].strip()[:150]
            if cleaned and cleaned not in names:
                names.append(cleaned)
    return names


def fetch_ifrc(read, now):
    """Read a bounded first page and keep emergencies in named natural-hazard classes."""
    now = now.astimezone(timezone.utc)
    since = (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
    query = urlencode({"limit": LIMIT, "ordering": "-disaster_start_date",
                       "disaster_start_date__gte": since.date().isoformat()})
    url = ENDPOINT + "?" + query
    data = json.loads(read(url))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("IFRC GO response has no results list")
    raw = data["results"]
    total = data.get("count")
    if type(total) is not int or total < len(raw) or len(raw) > LIMIT:
        raise ValueError("IFRC GO response has inconsistent pagination")
    events = {}
    outside_scope = invalid = 0
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("dtype"), dict):
            invalid += 1
            continue
        raw_type = entry["dtype"].get("name")
        if not isinstance(raw_type, str):
            invalid += 1
            continue
        category = HAZARDS.get(raw_type.casefold().strip())
        if category is None:
            outside_scope += 1
            continue
        moment = _time(entry.get("disaster_start_date"))
        number = entry.get("id")
        title = entry.get("name")
        if moment is None or type(number) is not int or number <= 0 or not isinstance(title, str) or not title.strip():
            invalid += 1
            continue
        if moment < since or moment > now:
            outside_scope += 1
            continue
        countries = _country_names(entry.get("countries"))
        key = f"ifrc:{number}"
        events[key] = {
            "source": "ifrc", "id": key, "title": title.strip()[:400], "category": category,
            "categories": [category], "source_category": raw_type, "time_basis": "Reported emergency start", "latitude": None, "longitude": None,
            "location_basis": "Countries reported by IFRC GO; no event coordinates supplied.",
            "country": ", ".join(countries) or None, "countries": countries, "alert_level": None,
            "time_utc": moment.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "url": f"https://go.ifrc.org/emergencies/{number}",
        }
    if raw and invalid == len(raw):
        raise ValueError("No IFRC emergency rows could be interpreted")
    rows = sorted(events.values(), key=lambda row: (row["time_utc"], row["id"]), reverse=True)
    return rows, {
        "total_count": len(raw), "agency_total": total, "source_has_more": bool(data.get("next")) or total > len(raw),
        "outside_scope_count": outside_scope, "invalid_count": invalid, "selection_limit": LIMIT,
        "source_query_url": url, "period_start": since.date().isoformat(),
    }, None
