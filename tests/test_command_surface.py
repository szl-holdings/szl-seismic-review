from command_observatory import command_page, command_payload


def _snapshot(event=None):
    return {"state": "fresh", "scope": "test", "retrieved_at": "2026-12-01T00:00:00Z",
            "source_url": "https://example.test", "events": [] if event is None else [event]}


def test_command_payload_combines_layers_and_exposes_explicit_forecast_contract():
    hazard = {"gdacs": _snapshot({"latitude": 35, "longitude": 139, "category": "Earthquake",
                                  "title": "Japan", "time_utc": "2026-12-01T00:00:00Z",
                                  "url": "https://www.gdacs.org/"}),
              "eonet": _snapshot(), "ifrc": _snapshot()}
    quake = {"usgs": _snapshot({"latitude": -12, "longitude": -76, "magnitude": 6.2,
                                "place": "Peru", "time_utc": "2026-12-01T00:00:00Z",
                                "url": "https://earthquake.usgs.gov/"}),
             "jma": _snapshot(), "igp": _snapshot()}
    payload = command_payload(hazard, quake)
    assert payload["counts"] == {"hazards": 1, "earthquakes": 1, "mapped": 2}
    assert payload["forecast"]["status"] == "experimental_baseline"
    assert payload["forecast"]["zones"]
    html = command_page(payload)
    assert "Holographic command surface" in html
    assert "Living Anatomy" in html
    assert "Second Brain" in html
    assert "command-scene" in html


def test_command_payload_handles_empty_fresh_feeds():
    empty = {name: _snapshot() for name in ("gdacs", "eonet", "ifrc")}
    quake = {name: _snapshot() for name in ("usgs", "jma", "igp")}
    payload = command_payload(empty, quake)
    assert payload["state"] == "fresh"
    assert payload["counts"]["mapped"] == 0
    assert payload["forecast"]["zones"] == []
