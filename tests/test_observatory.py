"""Regression coverage for catalogue state, geographic projection and safe source rendering."""

import json
import re
import unittest

from seismic_observatory import globe_figure, observatory_page


def report(**changes):
    record = {"id": "us-1", "time_utc": "2026-11-29T12:18:30Z", "latitude": 35, "longitude": 140,
              "depth_km": 24.5, "magnitude": 4.2, "place": "Offshore", "url": "https://earthquake.usgs.gov/event"}
    return {**record, **changes}


def snapshot(events, **changes):
    return {"state": "fresh", "scope": "USGS M2.5+ past week", "events": events, "count": len(events),
            "retrieved_at": "2026-11-29T13:00:00Z", "latest_event_at": "2026-11-29T12:18:30Z", **changes}


class TestObservatory(unittest.TestCase):
    def test_globe_uses_spherical_coordinates_and_preserves_source_magnitude_absence(self):
        fig = globe_figure([report(latitude=0, longitude=90, magnitude=None, depth_km=None)], "japan")
        self.assertEqual(fig["camera"], (36, 138))
        self.assertEqual(fig["points"][0]["xyz"], (0.0, 1.0, 0.0))
        self.assertIn("M —", fig["points"][0]["detail"])
        self.assertGreater(len(fig["coast"]), 100)

    def test_agency_labels_and_script_boundaries(self):
        place = 'X</script><img src=x onerror=alert(1)>'
        page = observatory_page(snapshot([report(place=place, url="https://usgs.gov.example.com/a")]))
        self.assertNotIn(place, page)
        self.assertNotIn("https://usgs.gov.example.com/a", page)
        spec = re.search(r'<script type="application/json" id="globe-scene">(.*?)</script>', page)
        self.assertEqual(json.loads(spec[1])["points"][0]["place"], place)
        self.assertIn("&lt;img", page)
        self.assertIn('id="static-globe"', page)

    def test_unknown_values_and_negative_depth(self):
        page = observatory_page(snapshot([report(depth_km=None, magnitude=None),
                                         report(id="us-2", depth_km=-2.0, magnitude=-1.0)]))
        self.assertIn("M -1.0", page)
        self.assertIn("1 plotted events", page)
        self.assertNotIn("nan", page.lower())

    def test_empty_current_vs_unavailable_vs_stale(self):
        no_data = observatory_page(snapshot([], state="unavailable", message="Timeout"))
        self.assertIn("Feed unavailable", no_data)
        self.assertIn("No feed available", no_data)
        self.assertNotIn("0 reports shown", no_data)
        self.assertIn("0 reports shown", observatory_page(snapshot([])))
        old = observatory_page(snapshot([report()], state="stale", message="Old edition"), auto=False)
        self.assertIn("Stale feed", old)
        self.assertIn("Old edition", old)
        self.assertIn("Automatic updates paused", old)
        self.assertIn('data-autorefresh="0"', old)

    def test_source_scope_and_timezones(self):
        data = snapshot([report()], retrieved_at="2026-11-29T13:45:00+09:00", edition_date="2026-11-29",
                        total_count=50)
        page = observatory_page(data, "jma", "japan")
        self.assertIn("29 Nov 2026 · 04:45 UTC", page)
        self.assertIn("2026-11-29 JST", page)
        self.assertIn("1 of 50 reports shown", page)
        self.assertIn("Depth by latitude", page)
        self.assertNotIn("plotly.com", page)
