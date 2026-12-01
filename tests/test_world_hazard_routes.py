import json
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

import app
import hazard_routes
from hazard_ifrc import fetch_ifrc


NOW = datetime(2026, 12, 1, 3, tzinfo=timezone.utc)


def emergency(number, category, countries=("Viet Nam",), time="2026-11-29T01:00:00Z"):
    return {"id": number, "dtype": {"name": category}, "name": "Reported event",
            "disaster_start_date": time, "countries": [{"name": c} for c in countries],
            "emergency_response_contact_email": "not-for-the-public-index@example.invalid"}


def test_ifrc_preserves_country_only_reports_and_bounds_its_time_and_types():
    raw = [emergency(3, "Flood", ["Paraguay", "Argentina", "Paraguay"]), emergency(4, "Epidemic"),
           emergency(5, "Earthquake", time="2026-10-01T12:00:00Z"), emergency(6, "Fire")]
    def read(url):
        parts = urlsplit(url)
        assert parts.hostname == "goadmin.ifrc.org"
        assert parse_qs(parts.query)["disaster_start_date__gte"] == ["2026-11-02"]
        return json.dumps({"count": 130, "results": raw, "next": "ignored"}).encode()
    rows, metadata, _ = fetch_ifrc(read, NOW)
    assert len(rows) == 1
    assert rows[0]["countries"] == ["Paraguay", "Argentina"]
    assert rows[0]["latitude"] is None and rows[0]["longitude"] is None
    assert rows[0]["url"] == "https://go.ifrc.org/emergencies/3"
    assert "contact" not in json.dumps(rows) and metadata["outside_scope_count"] == 3
    assert metadata["source_has_more"] and metadata["total_count"] == 4 and metadata["agency_total"] == 130


def test_ifrc_distinguishes_an_empty_selection_from_a_broken_feed():
    import pytest
    empty = lambda _: b'{"count":0,"results":[],"next":null}'
    assert fetch_ifrc(empty, NOW)[0] == []
    with pytest.raises(ValueError):
        fetch_ifrc(lambda _: b'{"detail":"error"}', NOW)
    with pytest.raises(ValueError):
        fetch_ifrc(lambda _: b'{"count":1,"results":[{}]}', NOW)


def test_place_index_preserves_overlaps_countryless_and_partial_sources():
    def event(source, countries):
        return {"id": source + ":1", "category": "Flood", "title": "River flood", "latitude": None,
                "longitude": None, "time_utc": "2026-11-29T12:00:00Z", "countries": countries,
                "location_basis": "Reported countries", "url": "https://example.org/event"}
    def feed(source):
        choices = {"gdacs": ["Peru", "Ecuador"], "eonet": []}
        rows = [event(source, choices[source])] if source in choices else []
        return {"state": "fresh" if source in choices else "unavailable", "events": rows}
    with TestClient(app.app) as client, patch.object(hazard_routes, "hazard_catalogue", side_effect=feed):
        result = client.get("/api/hazard-places")
        assert result.status_code == 200
        data = result.json()
        assert data["report_count"] == data["reported_place_count"] == 2
        assert [p["name"] for p in data["places"]] == ["Ecuador", "Peru"]
        assert data["places"][0]["reports"] == data["places"][1]["reports"]
        assert data["reports_without_reported_country"] == [{"source":"eonet", "id":"eonet:1"}]
        assert data["sources"]["ifrc"]["state"] == "unavailable"
        assert client.get("/api/hazards/ifrc").status_code == 503
        assert client.get("/api/hazards/other").status_code == 422
        assert client.get("/hazards?q=" + "a"*161).status_code == 422
    with TestClient(app.app) as client, patch.object(hazard_routes, "hazard_catalogue",
                                                   return_value={"state":"unavailable", "events":[]}):
        assert client.get("/api/hazard-places").status_code == 503
