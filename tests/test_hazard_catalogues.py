import json
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import patch
from xml.etree import ElementTree

from hazard_catalogues import EONET_URL, GDACS_URL, HazardCatalogueCache, _download


NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
G = "{http://www.gdacs.org}"
GEORSS = "{http://www.georss.org/georss}"


def nasa(key="EONET_2", categories=("wildfires",), geometry=None):
    if geometry is None:
        geometry = [{"type": "Point", "coordinates": [100, -7], "date": "2026-11-25T11:30:00Z"}]
    return {"id": key, "closed": None, "categories": [{"id": c} for c in categories],
            "title": "Agency observation", "geometry": geometry, "link": "https://example.org/untrusted"}


def alert(key="72", kind="FL", episode="1", when=NOW, point="-4 120", country="Indonesia", iso3="IDN"):
    fields = {"title": "Source title with <, &, characters", G+"eventtype": kind, G+"eventid": key,
              G+"episodeid": episode, G+"country": country, G+"iso3": iso3,
              G+"alertlevel": "Orange", "pubDate": format_datetime(NOW), G+"datemodified": format_datetime(when)}
    if point is not None:
        fields[GEORSS+"point"] = point
    item = ElementTree.Element("item")
    for tag, value in fields.items():
        ElementTree.SubElement(item, tag).text = value
    return item


def weekly(*rows, published=NOW):
    rss = ElementTree.Element("rss")
    chan = ElementTree.SubElement(rss, "channel")
    ElementTree.SubElement(chan, "title").text = "GDACS"
    ElementTree.SubElement(chan, "pubDate").text = format_datetime(published)
    chan.extend(rows)
    return ElementTree.tostring(rss)


class HazardCatalogues(unittest.TestCase):
    def setUp(self):
        self.responses = {}
        self.ticks = 0
        self.requests = []
        self.cache = HazardCatalogueCache(self.read, lambda: self.ticks,
                                         lambda: NOW + timedelta(seconds=self.ticks))

    def read(self, url):
        self.requests.append(url)
        value = self.responses[url]
        if isinstance(value, Exception):
            raise value
        return value

    def test_latest_geometry_and_antimeridian_polygon_marker(self):
        polygon = {"type": "Polygon", "coordinates": [[[179, 10], [-179, 10], [-179, 12], [179, 10]]],
                   "date": "2026-11-28T12:30:00+02:00"}
        earlier = {"type": "Point", "coordinates": [4, 50], "date": "2026-11-20T10:00:00Z"}
        row = nasa(categories=("landslides", "floods"), geometry=[polygon, earlier])
        self.responses[EONET_URL] = json.dumps({"events": [row, nasa("EONET_1", ["manmade"])]})
        snap = self.cache.get("eonet")
        self.assertEqual((snap["state"], snap["count"], snap["total_count"], snap["mapped_count"]),
                         ("fresh", 1, 2, 1))
        self.assertEqual(snap["excluded_count"], 1)
        report = snap["events"][0]
        self.assertEqual((report["latitude"], report["longitude"]), (10, 179))
        self.assertIn("polygon vertex", report["location_basis"])
        self.assertEqual(report["time_utc"], "2026-11-28T10:30:00.000Z")
        self.assertEqual(report["categories"], ["Landslide", "Flood"])
        self.assertEqual(report["id"], "eonet:EONET_2")
        self.assertEqual(report["url"], "https://eonet.gsfc.nasa.gov/api/v3/events/EONET_2")
        self.assertIsNone(report["alert_level"])
        self.assertIsNone(snap["published_at"])

    def test_unknown_geometry_keeps_dated_report_in_register(self):
        geometry = [{"type": "LineString", "coordinates": [[5, 1], [6, 2]], "date": NOW.isoformat()}]
        self.responses[EONET_URL] = json.dumps({"events": [nasa(geometry=geometry)]})
        snap = self.cache.get("eonet")
        self.assertEqual((snap["state"], snap["count"], snap["mapped_count"]), ("fresh", 1, 0))
        self.assertIsNone(snap["events"][0]["latitude"])

    def test_undated_eonet_record_disclosed_without_losing_other_events(self):
        self.responses[EONET_URL] = json.dumps({"events": [nasa(geometry=[]), nasa("EONET_19")]})
        snap = self.cache.get("eonet")
        self.assertEqual((snap["state"], snap["count"], snap["total_count"], snap["undated_count"]),
                         ("fresh", 1, 2, 1))
        self.assertIn("without a dated observation", snap["message"])
        self.ticks = 901
        self.responses[EONET_URL] = json.dumps({"events": [nasa(geometry=[{"type": "Point"}])]})
        no_dates = self.cache.get("eonet")
        self.assertEqual((no_dates["state"], no_dates["count"], no_dates["undated_count"]), ("stale", 0, 1))

    def test_gdacs_retains_truncated_compound_names_with_multiple_countries(self):
        original = "France, Saint Helena, Ascension and Tris, Bonaire, Sint Eustatius and Saba"
        self.responses[GDACS_URL] = weekly(alert(country=original, iso3="FRA"),
                                           alert(key="73", country="Saint Helena, Ascension and Tris", iso3="SHN"))
        multiple, single = self.cache.get("gdacs")["events"]
        self.assertEqual(multiple["country"], original)
        self.assertEqual(multiple["countries"], ["France", "Saint Helena, Ascension and Tris",
                                                 "Bonaire, Sint Eustatius and Saba"])
        self.assertEqual(single["countries"], ["Saint Helena, Ascension and Tris"])

    def test_eonet_stale_observations_and_invalid_report(self):
        geom = [{"type": "Point", "coordinates": [-171, 51], "date": "2025-12-01T00:00:00Z"}]
        self.responses[EONET_URL] = json.dumps({"events": [nasa(geometry=geom)]})
        self.assertEqual(self.cache.get("eonet")["state"], "stale")
        self.responses[EONET_URL] = json.dumps({"events": [nasa("example.org")]})
        self.ticks = 86500
        self.assertEqual(self.cache.get("eonet")["state"], "unavailable")

    def test_gdacs_revision_grouping_and_country_only_report(self):
        older = alert(episode="2", when=NOW - timedelta(hours=1))
        newest = alert(episode="3", point=None, country="Indonesia, Papua New Guinea")
        other = alert(kind="EQ", country="Rat Islands, Aleutian Islands", iso3="")
        self.responses[GDACS_URL] = weekly(newest, other, older)
        snap = self.cache.get("gdacs")
        self.assertEqual((snap["state"], snap["count"], snap["mapped_count"], snap["total_count"]),
                         ("fresh", 2, 1, 3))
        report, offshore = snap["events"]
        self.assertEqual(report["episode_id"], "3")
        self.assertEqual(report["id"], "gdacs:FL:72")
        self.assertEqual(report["country"], "Indonesia, Papua New Guinea")
        self.assertEqual(report["countries"], ["Indonesia", "Papua New Guinea"])
        self.assertEqual(report["alert_level"], "Orange")
        self.assertIsNone(report["longitude"])
        self.assertEqual(report["url"], "https://www.gdacs.org/report.aspx?eventtype=FL&eventid=72&episodeid=3")
        self.assertEqual(offshore["countries"], [])
        self.assertEqual(offshore["country"], "Rat Islands, Aleutian Islands")
        self.assertEqual((offshore["latitude"], offshore["longitude"]), (-4, 120))
        self.assertEqual(snap["latest_event_at"], "2026-12-01T12:00:00.000Z")
        self.assertEqual(snap["published_at"], snap["latest_event_at"])

    def test_gdacs_display_cap_preserves_provider_and_unique_counts(self):
        self.responses[GDACS_URL] = weekly(*(alert(str(i)) for i in range(603)))
        snap = self.cache.get("gdacs")
        self.assertEqual((snap["count"], snap["unique_count"], snap["total_count"]), (600, 603, 603))

    def test_parse_error_cannot_be_observed_zero(self):
        self.responses[GDACS_URL] = b'<rss><channel><pubDate>today</pubDate></channel></rss>'
        snap = self.cache.get("gdacs")
        self.assertEqual(snap["state"], "unavailable")
        self.assertIsNone(snap["retrieved_at"])
        self.ticks = 65
        self.responses[GDACS_URL] = weekly()
        snap = self.cache.get("gdacs")
        self.assertEqual((snap["state"], snap["count"]), ("fresh", 0))
        self.assertIsNotNone(snap["retrieved_at"])
        self.assertIsNone(snap["latest_event_at"])

    def test_stale_publication_independent_cache_failure_and_expiry(self):
        self.responses[GDACS_URL] = weekly(alert(), published=NOW - timedelta(days=1))
        first = self.cache.get("gdacs")
        self.assertEqual(first["state"], "stale")
        self.assertIn("publication time", first["message"])
        self.responses[EONET_URL] = json.dumps({"events": []})
        self.assertEqual(self.cache.get("eonet")["state"], "fresh")
        self.responses[GDACS_URL] = TimeoutError("private diagnostics")
        self.ticks = 400
        retry = self.cache.get("gdacs")
        self.assertEqual((retry["events"], retry["retrieved_at"]), (first["events"], first["retrieved_at"]))
        self.assertNotEqual(retry["last_attempt_at"], first["last_attempt_at"])
        self.assertNotIn("private", str(retry))
        self.ticks = 86450
        self.assertEqual(self.cache.get("gdacs")["state"], "unavailable")

    def test_gdacs_rejects_invalid_coordinate_and_disallowed_xml_declaration(self):
        self.responses[GDACS_URL] = weekly(alert(point="91 190"))
        self.assertEqual(self.cache.get("gdacs")["state"], "unavailable")
        self.ticks = 61
        self.responses[GDACS_URL] = b'<!DOCTYPE rss [<!ENTITY title "entity">]>' + weekly().replace(b"GDACS", b"&title;")
        self.assertEqual(self.cache.get("gdacs")["state"], "unavailable")

    def test_provider_paths_reject_non_public_input_before_connecting(self):
        with patch("http.client.HTTPSConnection") as conn:
            for url in ("https://example.org/xml/rss_7d.xml","https://www.gdacs.org/other",
                        "http://www.gdacs.org/xml/rss_7d.xml","https://userinfo@www.gdacs.org/xml/rss_7d.xml"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    _download(url)
            conn.assert_not_called()
        with self.assertRaises(ValueError):
            self.cache.get("other")
        self.assertEqual(self.requests, [])
