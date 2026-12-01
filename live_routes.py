"""Public, read-only earthquake observations, separate from the review database."""

from html import escape
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse

if __package__:
    from .live_catalogues import live_catalogue
    from .seismic_observatory import observatory_page
else:
    from live_catalogues import live_catalogue
    from seismic_observatory import observatory_page

Source = Literal["usgs", "jma", "igp"]
Region = Literal["world", "japan", "peru"]
router = APIRouter()


@router.get("/api/live/{source}")
def catalogue_data(source: Source):
    snapshot = live_catalogue(source)
    status = 503 if snapshot["state"] == "unavailable" else 200
    return JSONResponse(snapshot, status_code=status)


@router.get("/live", response_class=HTMLResponse)
def observatory(source: Source = "usgs", region: Region | None = None, auto: bool = True):
    camera = region or {"usgs": "world", "jma": "japan", "igp": "peru"}[source]
    return HTMLResponse(observatory_page(live_catalogue(source), source, camera, auto=auto),
                        headers={"Cache-Control": "no-store"})


@router.get("/live/brief", response_class=HTMLResponse, include_in_schema=False)
def homepage_feed():
    snapshot = live_catalogue("usgs")
    state = snapshot["state"]
    heading = {"fresh": "Latest USGS report", "stale": "Last available USGS report",
               "unavailable": "USGS feed unavailable"}[state]
    events = snapshot["events"]
    if events:
        event = events[0]
        magnitude = f'M{event["magnitude"]:.1f} · ' if event["magnitude"] is not None else ""
        line = escape(magnitude + (event["place"] or "Location unspecified"))
        detail = escape(event["time_utc"].replace("T", " ").replace("Z", " UTC"))
    else:
        line = "No reports in this feed window." if state == "fresh" else escape(snapshot["message"])
        detail = ""
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="refresh" content="300"><title>{heading}</title>'
            f'<link rel="stylesheet" href="/assets/live-brief.css"></head><body>'
            f'<small>{heading}</small><strong>{line}</strong><time>{detail}</time></body></html>')
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
