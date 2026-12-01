"""Interactive world command surface for live hazards, earthquakes and SZL organs.

The forecast panel is deliberately a transparent recency-weighted baseline. It
describes observed reporting intensity and does not claim a validated disaster
prediction model.
"""

import json
import math
from datetime import UTC, datetime
from html import escape

if __package__:
    from .hazard_observatory import PALETTE
    from .seismic_observatory import _globe_geography, _timestamp, _xyz
else:
    from hazard_observatory import PALETTE
    from seismic_observatory import _globe_geography, _timestamp, _xyz


ORG = "https://huggingface.co/SZLHOLDINGS"
ORG_SPACES = "https://huggingface.co/spaces/SZLHOLDINGS"


def _h(value):
    return escape(str(value), quote=True)


def _when(value):
    try:
        return datetime.fromisoformat(str(value)).astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def _age_hours(value, now):
    moment = _when(value)
    return max(0.0, (now - moment).total_seconds() / 3600) if moment else 720.0


def _hazard_points(hazards, now):
    points = []
    for source, snapshot in hazards.items():
        for event in snapshot.get("events", []):
            lat, lon = event.get("latitude"), event.get("longitude")
            if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
                continue
            age = _age_hours(event.get("time_utc"), now)
            category = event.get("category") or "Unclassified"
            points.append({
                "xyz": _xyz(lat, lon), "kind": "hazard", "source": source,
                "color": PALETTE.get(category, "#b0cbd2"), "radius": 3.0,
                "title": event.get("title", "Hazard report")[:240],
                "detail": f"{source.upper()} · {category} · {_timestamp(event.get('time_utc'))}",
                "age_hours": round(age, 2), "url": event.get("url", ""),
            })
    return points


def _quake_points(quakes, now):
    points = []
    for source, snapshot in quakes.items():
        for event in snapshot.get("events", []):
            age = _age_hours(event.get("time_utc"), now)
            magnitude = event.get("magnitude")
            magnitude = float(magnitude) if isinstance(magnitude, (int, float)) else 0.0
            points.append({
                "xyz": _xyz(event["latitude"], event["longitude"]), "kind": "earthquake",
                "source": source, "color": "#ffd078", "radius": min(9.0, 2.6 + max(0, magnitude) * 0.75),
                "title": event.get("place") or event.get("id", "Earthquake"),
                "detail": f"{source.upper()} · M {magnitude:.1f} · {_timestamp(event.get('time_utc'))}",
                "age_hours": round(age, 2), "url": event.get("url", ""),
            })
    return points


def _forecast(points, now):
    """Create transparent 15-degree observed-intensity cells for the next 72h."""
    cells = {}
    for point in points:
        xyz = point["xyz"]
        lat = math.degrees(math.asin(max(-1.0, min(1.0, xyz[2]))))
        lon = math.degrees(math.atan2(xyz[1], xyz[0]))
        key = (math.floor((lat + 90) / 15), math.floor((lon + 180) / 15))
        recency = math.exp(-point["age_hours"] / 72.0)
        weight = 1.5 if point["kind"] == "earthquake" else 1.0
        cells[key] = cells.get(key, 0.0) + weight * recency
    if not cells:
        return []
    maximum = max(cells.values())
    result = []
    for (lat_cell, lon_cell), value in sorted(cells.items(), key=lambda item: item[1], reverse=True)[:18]:
        lat = lat_cell * 15 - 82.5
        lon = lon_cell * 15 - 172.5
        result.append({"xyz": _xyz(lat, lon, 1.04), "score": round(100 * value / maximum, 1),
                       "reports": round(value, 2), "label": f"{lat_cell * 15 - 90:+d}° to {lat_cell * 15 - 75:+d}°, "
                                                                  f"{lon_cell * 15 - 180:+d}° to {lon_cell * 15 - 165:+d}°"})
    return result


def command_payload(hazards, quakes):
    now = datetime.now(UTC)
    hazard_points = _hazard_points(hazards, now)
    quake_points = _quake_points(quakes, now)
    points = hazard_points + quake_points
    states = [snap.get("state") for snap in [*hazards.values(), *quakes.values()]]
    state = "fresh" if states and all(item == "fresh" for item in states) else "stale"
    return {
        "retrieved_at": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "state": state, "points": points, "geography": _globe_geography(),
        "counts": {"hazards": len(hazard_points), "earthquakes": len(quake_points), "mapped": len(points)},
        "sources": {name: {key: snap.get(key) for key in ("state", "scope", "retrieved_at", "source_url")}
                    for name, snap in {**hazards, **quakes}.items()},
        "forecast": {"status": "experimental_baseline", "method": "72-hour recency-weighted reporting intensity",
                     "horizon_hours": 72, "zones": _forecast(points, now),
                     "interpretation": "Research signal for prioritizing attention. It is not a validated disaster prediction."},
        "organs": [
            {"name": "Living Anatomy", "role": "3D navigable organ map", "url": f"{ORG_SPACES}/living-anatomy", "status": "linked"},
            {"name": "Second Brain", "role": "retrieval and source-bound memory", "url": f"{ORG_SPACES}/szl-second-brain", "status": "linked"},
            {"name": "Khipu", "role": "governed local reasoning", "url": "https://huggingface.co/SZLHOLDINGS/SZL-Khipu-1.5B-GGUF", "status": "linked"},
            {"name": "Anatomy tutor", "role": "anatomy adapter candidate", "url": "https://huggingface.co/SZLHOLDINGS/anatomy-tutor-r1", "status": "measured_candidate"},
        ],
        "model_contract": {"state": "candidate_wired", "model": "SZLHOLDINGS/SZL-Khipu-1.5B-GGUF",
                           "runtime": "Ollama when SZL_BRAIN_ENDPOINT is configured",
                           "training": "Use HF Jobs on an approved GPU for a new forecast adapter. No production forecast claim is minted here."},
    }


def command_page(payload, *, auto=True):
    scene = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    scene = scene.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
    counts = payload["counts"]
    forecast = payload["forecast"]
    organs = "".join(f'<li><a href="{_h(item["url"])}" target="_blank" rel="noopener noreferrer">'
                     f'<strong>{_h(item["name"])}</strong><span>{_h(item["role"])}</span></a>'
                     f'<em class="organ-status {item["status"]}">{_h(item["status"].replace("_", " "))}</em></li>'
                     for item in payload["organs"])
    source_lines = "".join(f'<li><span>{_h(name.upper())}</span><strong>{_h(info.get("state", "unknown"))}</strong>'
                           f'<small>{_h(info.get("scope") or "")}</small></li>'
                           for name, info in payload["sources"].items())
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SZL Holographic Command Surface</title><link rel="stylesheet" href="/assets/observatory.css">
<link rel="stylesheet" href="/assets/command.css"><script defer src="/assets/command.js"></script></head>
<body class="command" data-autorefresh="{int(auto)}"><a class="skip" href="#main">Skip to command surface</a>
<header><div class="headinner"><a class="brand" href="/">SZL <span>Seismic Review</span></a>
<nav aria-label="Workspace"><a href="/live">Earthquakes</a><a href="/hazards">Hazards</a><a href="/command" aria-current="page">Command surface</a></nav></div></header>
<main id="main"><div class="command-title"><div><p class="eyebrow">SZL HOLDINGS / WORLD MODEL</p><h1>Holographic command surface</h1>
<p>Live hazard and earthquake evidence with an interactive 3D globe, attention zones, and links into the SZL anatomy and memory organs.</p></div>
<a class="refresh" href="/command?auto={str(not auto).lower()}">{'Pause auto-refresh' if auto else 'Enable auto-refresh'}</a></div>
<section class="command-grid"><div class="holo-panel globe-panel"><div class="panel-top"><div><h2>World state</h2><p class="subtle">Drag to rotate · arrow keys move · click a point for its source.</p></div>
<span class="state {payload['state']}">{_h(payload['state'])}</span></div>
<div class="holo-stage"><canvas id="command-globe" tabindex="0" role="img" aria-label="Interactive 3D globe of live hazard and earthquake reports"></canvas>
<div class="holo-tools" aria-label="Globe controls"><button data-action="in" type="button">+</button><button data-action="out" type="button">−</button><button data-action="reset" type="button">Reset</button></div></div>
<div class="layer-controls"><label><input type="checkbox" data-layer="hazard" checked> Hazard reports</label><label><input type="checkbox" data-layer="earthquake" checked> Earthquakes</label><label><input type="checkbox" data-layer="forecast" checked> Attention zones</label></div><output id="command-point" hidden></output></div>
<aside class="command-rail"><section class="holo-panel"><h2>Observed now</h2><div class="command-metrics"><div><span>Hazard reports</span><strong>{counts['hazards']:,}</strong></div><div><span>Earthquakes</span><strong>{counts['earthquakes']:,}</strong></div><div><span>Mapped signals</span><strong>{counts['mapped']:,}</strong></div></div><p id="command-refresh">Retrieved {_h(_timestamp(payload['retrieved_at']))}. Updates every five minutes while open.</p></section>
<section class="holo-panel forecast"><div class="panel-top"><h2>Attention zones</h2><span class="forecast-badge">research baseline</span></div><p>{_h(forecast['interpretation'])}</p><p><strong>{len(forecast['zones'])}</strong> cells ranked over a <strong>{forecast['horizon_hours']}-hour</strong> horizon.</p><ol>{''.join(f'<li><span>{_h(zone["label"])}</span><b>{zone["score"]:.1f}</b></li>' for zone in forecast['zones'][:8])}</ol></section>
<section class="holo-panel"><h2>Connected organs</h2><ul class="organs">{organs}</ul></section></aside></section>
<section class="command-lower"><section class="holo-panel"><h2>Source status</h2><ul class="source-list">{source_lines}</ul></section><section class="holo-panel"><h2>Model contract</h2><p><strong>{_h(payload['model_contract']['model'])}</strong></p><p>{_h(payload['model_contract']['runtime'])}</p><p>{_h(payload['model_contract']['training'])}</p><a href="{ORG}" target="_blank" rel="noopener noreferrer">Open SZL Hugging Face estate ↗</a></section></section>
<script type="application/json" id="command-scene">{scene}</script></main><footer><span>SZL Holdings · Holographic command surface</span><a href="/api/command/observatory">Machine-readable state</a></footer></body></html>'''
