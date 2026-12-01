"""Public, read-only global natural-event reporting routes."""

import asyncio
from collections import defaultdict
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse

if __package__:
    from .hazard_catalogues import hazard_catalogue
    from .hazard_observatory import hazard_page
else:
    from hazard_catalogues import hazard_catalogue
    from hazard_observatory import hazard_page

Provider = Literal["gdacs", "eonet", "ifrc"]
Selection = Literal["all", "gdacs", "eonet", "ifrc"]
PROVIDERS = ("gdacs", "eonet", "ifrc")
router = APIRouter()
NO_STORE = {"Cache-Control": "no-store"}


async def _snapshots(source="all"):
    providers = PROVIDERS if source == "all" else (source,)
    results = await asyncio.gather(*(asyncio.to_thread(hazard_catalogue, name) for name in providers))
    return dict(zip(providers, results, strict=True))


@router.get("/api/hazards/{source}")
def hazard_feed(source: Provider):
    snapshot = hazard_catalogue(source)
    status = 503 if snapshot["state"] == "unavailable" else 200
    return JSONResponse(snapshot, status_code=status, headers=NO_STORE)


@router.get("/hazards", response_class=HTMLResponse)
async def world_hazards(source: Selection = "all", hazard: Annotated[str, Query(max_length=100)] = "all",
                        q: Annotated[str, Query(max_length=160)] = "", auto: bool = True):
    snapshots = await _snapshots(source)
    return HTMLResponse(hazard_page(snapshots, source, hazard, q=q, auto=(auto is True)), headers=NO_STORE)


@router.get("/api/hazard-places")
async def hazard_places():
    snapshots = await _snapshots()
    places = defaultdict(list)
    reports = []
    without_country = []
    sources = {}
    for name, snapshot in snapshots.items():
        sources[name] = {key: snapshot.get(key) for key in ("state", "scope", "retrieved_at", "message")}
        for event in snapshot["events"]:
            ref = {"source": name, "id": event["id"]}
            countries = list(dict.fromkeys(event.get("countries") or []))
            reports.append({**ref, "title": event["title"], "category": event["category"],
                            "date_utc": event["time_utc"], "date_basis": event.get("time_basis"),
                            "reported_place": event.get("country"), "countries": countries, "url": event["url"],
                            "latitude": event["latitude"], "longitude": event["longitude"],
                            "location_basis": event["location_basis"]})
            if not countries:
                without_country.append(ref)
            for country in countries:
                places[country].append(ref)
    status = 503 if all(s["state"] == "unavailable" for s in sources.values()) else 200
    return JSONResponse({
        "coverage": "Country and territory names as reported by the agencies. Spellings may differ for the same place. Reports can overlap across agencies or list several countries. Coordinates and titles are retained when an agency supplies no country.",
        "sources": sources, "reported_place_count": len(places), "report_count": len(reports),
        "places": [{"name": name, "reports": places[name]} for name in sorted(places, key=str.casefold)],
        "reports_without_reported_country": without_country, "reports": reports,
    }, status_code=status, headers=NO_STORE)
