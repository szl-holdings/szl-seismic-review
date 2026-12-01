"""Read-only command surface combining the existing live agency catalogues."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse, JSONResponse

if __package__:
    from .command_observatory import command_page, command_payload
    from .hazard_catalogues import hazard_catalogue
    from .live_catalogues import live_catalogue
else:
    from command_observatory import command_page, command_payload
    from hazard_catalogues import hazard_catalogue
    from live_catalogues import live_catalogue


router = APIRouter()
NO_STORE = {"Cache-Control": "no-store"}
HAZARD_SOURCES = ("gdacs", "eonet", "ifrc")
QUAKE_SOURCES = ("usgs", "jma", "igp")


async def _payload():
    hazard_results, quake_results = await asyncio.gather(
        asyncio.gather(*(asyncio.to_thread(hazard_catalogue, source) for source in HAZARD_SOURCES)),
        asyncio.gather(*(asyncio.to_thread(live_catalogue, source) for source in QUAKE_SOURCES)),
    )
    return command_payload(dict(zip(HAZARD_SOURCES, hazard_results, strict=True)),
                          dict(zip(QUAKE_SOURCES, quake_results, strict=True)))


@router.get("/api/command/observatory")
async def command_observatory_data():
    return JSONResponse(await _payload(), headers=NO_STORE)


@router.get("/command", response_class=HTMLResponse)
async def command_surface(auto: Annotated[bool, Query()] = True):
    return HTMLResponse(command_page(await _payload(), auto=auto is True), headers=NO_STORE)
