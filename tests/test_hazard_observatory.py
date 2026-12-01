"""Coverage, filtering, geographic honesty and safe HTML for the hazard reader."""

import json
import re
import unittest

from hazard_observatory import hazard_page


def record(key, title, category, *, countries=(), coords=(14, 32), url=None):
    links = {"eonet": "https://eonet.gsfc.nasa.gov/", "gdacs": "https://www.gdacs.org/",
             "ifrc": "https://go.ifrc.org/emergencies/2"}
    return {"id": f"{key}-{title}", "title": title, "category": category, "categories": [category],
            "latitude": coords[0], "longitude": coords[1], "location_basis": "Agency point",
            "countries": list(countries), "country": None, "url": url or links[key],
            "alert_level": None, "time_utc": "2026-11-30T12:00:00Z", "source": key}


def snapshot(key, events, state="fresh"):
    return {"source": key, "scope": f"{key} feed selection", "events": events, "state": state,
            "retrieved_at": "2026-12-01T00:40:00Z", "last_attempt_at": "2026-12-01T00:40:00Z",
            "message": "Most recent response could not be retrieved" if state != "fresh" else ""}


def scene(page):
    return json.loads(re.search('<script type="application/json" id="globe-scene">(.+?)</script>', page)[1])


class HazardPageTests(unittest.TestCase):
    def setUp(self):
        self.snaps = {
            "eonet": snapshot("eonet", [record("eonet", "Aoba ash plume", "Volcano", coords=(-15.4, 167.8))]),
            "gdacs": snapshot("gdacs", [record("gdacs", "Coastal floods", "Flood", countries=["Perú"])]),
            "ifrc": snapshot("ifrc", [record("ifrc", "Coastal floods", "Flood", countries=["Perú"],
                                             coords=(None, None))]),
        }

    def test_distinct_reports_and_unlocated(self):
        page = hazard_page(self.snaps)
        self.assertIn("3 reports · 2 mapped · 1 without coordinates", page)
        self.assertEqual(len(scene(page)["points"]), 2)
        self.assertEqual(page.count('<tr data-source='), 3)
        self.assertIn("Coordinates unavailable", page)
        self.assertIn("Country unspecified", page)
        self.assertIn('href="/api/hazard-places"', page)
        self.assertIn('href="/live"', page)
        self.assertIn('href="https://alertingauthority.wmo.int/"', page)
        self.assertIn("GDACS", page)
        self.assertIn("IFRC GO", page)
        self.assertIn("NASA EONET", page)
        self.assertIn('<svg viewBox="0 0 720 360"', page)

    def test_filters_and_links(self):
        page = hazard_page(self.snaps, "all", "FLOOD", q="peru coastal", auto=False)
        self.assertIn("2 reports · 1 mapped", page)
        self.assertNotIn('data-event-id="eonet', page)
        self.assertEqual(page.count('<tr data-source='), 2)
        self.assertIn('value="peru coastal"', page)
        self.assertIn("q=peru+coastal", page)
        self.assertIn('<option value="Perú">', page)
        self.assertIn('data-autorefresh="0"', page)
        self.assertIn("No matching reports", hazard_page(self.snaps, q="No such place"))
        self.assertIn("1 report · 0 mapped", hazard_page(self.snaps, "ifrc", "Flood", q="PERU"))

    def test_vietnam_alias_preserves_each_source_label(self):
        snaps = {
            "gdacs": snapshot("gdacs", [record("gdacs", "Coastal flood", "Flood", countries=["Vietnam"])]),
            "ifrc": snapshot("ifrc", [record("ifrc", "Flood response", "Flood", countries=["Viet Nam"])]),
        }
        for q in ("Viet Nam", "Vietnam", "Việt Nam"):
            page = hazard_page(snaps, q=q)
            self.assertEqual(page.count('<tr data-source='), 2)
            self.assertIn('<option value="Vietnam">', page)
            self.assertIn('<option value="Viet Nam">', page)

    def test_status_and_abnormal_coordinates(self):
        mixed = dict(self.snaps)
        mixed["gdacs"] = snapshot("gdacs", [], state="unavailable")
        mixed["gdacs"]["last_attempt_at"] = None
        page = hazard_page(mixed)
        self.assertIn("Partial or cached coverage", page)
        self.assertIn('data-source-status="gdacs" data-state="unavailable"', page)
        page = hazard_page(mixed, "gdacs")
        self.assertIn("Feed data is unavailable.", page)
        self.assertNotIn("No matching reports", page)
        event = record("eonet", "Zero meridian", "Flood", coords=(0, 0))
        bad = record("eonet", "Bad location", "Flood", coords=(91, float("nan")))
        page = hazard_page({"eonet": snapshot("eonet", [event, bad])})
        self.assertIn("2 reports · 1 mapped", page)
        self.assertEqual(scene(page)["points"][0]["xyz"], [1.0, 0.0, 0.0])

    def test_offshore_region_is_searchable_and_not_a_country(self):
        event = record("gdacs", "Marine event", "Earthquake")
        event["country"] = "Southern Pacific Ocean"
        page = hazard_page({"gdacs": snapshot("gdacs", [event])}, q="southern pacific")
        self.assertIn("1 report · 1 mapped", page)
        self.assertIn("Southern Pacific Ocean<span", page)
        self.assertIn("Agency-reported place · Country unspecified", page)
        self.assertNotIn('<option value="Southern Pacific Ocean">', page)
        event["time_utc"] = "2026-11-30"
        self.assertIn("30 Nov 2026<span", hazard_page({"gdacs": snapshot("gdacs", [event])}))
        self.assertIn("Reported emergency start", hazard_page(self.snaps, "ifrc"))

    def test_agency_link_and_markup_safety(self):
        name = '</script><img src=x onerror="x">'
        good = record("eonet", name, "Flood", url="https://nasa.gov.example.com/?injected=y")
        page = hazard_page({"eonet": snapshot("eonet", [good])})
        self.assertNotIn("nasa.gov.example.com", page)
        self.assertNotIn(name, page)
        self.assertEqual(scene(page)["points"][0]["place"], name)
        self.assertNotIn('<img src=x', hazard_page(self.snaps, q=name))
        self.assertIn('href="https://www.gdacs.org/"', hazard_page(self.snaps, "gdacs"))

    def test_category_alias_and_secondary_classifications(self):
        ev = record("eonet", "Cyclone track", "Severe storm")
        ev["categories"].append("Tropical cyclone")
        page = hazard_page({"eonet": snapshot("eonet", [ev])}, hazard="tropical-cyclone")
        self.assertIn('value="Tropical cyclone" selected', page)
        self.assertIn("Severe storm, Tropical cyclone", page)
        self.assertEqual(len(scene(page)["points"]), 1)


if __name__ == "__main__":
    unittest.main()
