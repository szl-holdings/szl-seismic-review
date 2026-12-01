"""Exercise the public HTTP and homepage contracts without contacting agencies."""

from fastapi.testclient import TestClient

import app
import live_routes


def test_readonly_catalogue_and_unavailable_source(monkeypatch):
    def unavailable(source):
        return {"source": source, "state": "unavailable", "events": [], "count": 0,
                "total_count": 0, "message": "Agency feed is unavailable."}

    monkeypatch.setattr(live_routes, "live_catalogue", unavailable)
    with TestClient(app.app) as client:
        assert "/live/brief" in client.get("/").text
        response = client.get("/api/live/jma")
        assert response.status_code == 503 and response.json()["state"] == "unavailable"
        assert response.headers["cache-control"] == "no-store"
        assert client.get("/api/live/unknown").status_code == 422
        assert client.post("/api/live/usgs").status_code == 405
        globe = client.get("/live?source=jma")
        assert globe.status_code == 200 and "Feed unavailable" in globe.text
        assert "script-src 'self';" in globe.headers["content-security-policy"]
        assert client.get("/live?region=unknown").status_code == 422
        assert "USGS feed unavailable" in client.get("/live/brief").text
        assert client.get("/api/summary").json()["published_count"] == 200


def test_homepage_discloses_last_known_report_and_escapes_agency_text(monkeypatch):
    event = {"time_utc": "2026-11-30T04:00:00.000Z", "magnitude": None, "place": "Offshore A & B"}
    monkeypatch.setattr(live_routes, "live_catalogue", lambda _: {"state": "stale", "events": [event]})
    with TestClient(app.app) as client:
        response = client.get("/live/brief")
        assert response.status_code == 200
        assert "Last available USGS report" in response.text and "A &amp; B" in response.text
        assert "2026-11-30 04:00:00.000 UTC" in response.text
