import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

from live_catalogues import CatalogueCache, IGP_LAYER, JMA_BASE, MAX_EVENTS, USGS_URL


class LiveCatalogueTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 1, 0, tzinfo=timezone.utc)
        self.ticks = 0
        self.responses = {}
        self.requested = []
        self.cache = CatalogueCache(self.read, lambda: self.ticks, lambda: self.now + timedelta(seconds=self.ticks))

    def read(self, url):
        self.requested.append(url)
        value = self.responses[url]
        if isinstance(value, Exception):
            raise value
        return value

    def usgs(self, ids, offset_hours=0, kind="earthquake"):
        stamp = int(self.now.timestamp() * 1000)
        features = [{"id": key, "geometry": {"type": "Point", "coordinates": [141.1, 36.2, 12]},
                     "properties": {"type": kind, "mag": 3.2, "magType": "mb",
                                    "time": stamp + i * 1000, "place": "Pacific"}}
                    for i, key in enumerate(ids)]
        self.responses[USGS_URL] = json.dumps({"type": "FeatureCollection", "features": features,
                                               "metadata": {"generated": stamp + offset_hours * 3600000}}).encode()

    def test_recent_first_with_source_counts_and_official_links(self):
        self.usgs([str(i) for i in range(MAX_EVENTS + 2)])
        r = self.cache.get("usgs")
        self.assertEqual((r["state"], r["count"], r["total_count"]), ("fresh", MAX_EVENTS, MAX_EVENTS + 2))
        newest = r["events"][0]
        self.assertEqual(newest["id"], "usgs:" + str(MAX_EVENTS + 1))
        self.assertEqual(newest["url"], "https://earthquake.usgs.gov/earthquakes/eventpage/" + str(MAX_EVENTS + 1))
        self.assertEqual(newest["time_utc"], r["latest_event_at"])

    def test_real_empty_feed_is_distinct_from_failure(self):
        self.usgs(["blast"], kind="quarry blast")
        self.assertEqual(self.cache.get("usgs")["state"], "fresh")
        self.assertEqual(self.cache.get("usgs")["events"], [])
        self.assertIsNone(self.cache.get("usgs")["latest_event_at"])
        self.assertEqual(self.requested, [USGS_URL])

    def test_stale_cache_preserves_original_observation_and_expires(self):
        self.usgs(["stable"])
        initial = self.cache.get("usgs")
        self.responses[USGS_URL] = OSError("sensitive internal network detail")
        self.ticks = 121
        stale = self.cache.get("usgs")
        self.assertEqual(stale["state"], "stale")
        self.assertEqual(stale["retrieved_at"], initial["retrieved_at"])
        self.assertNotEqual(stale["last_attempt_at"], initial["last_attempt_at"])
        self.assertEqual(stale["events"], initial["events"])
        self.assertNotIn("sensitive", str(stale))
        self.ticks += 30
        self.cache.get("usgs")
        self.assertEqual(len(self.requested), 2)
        self.ticks = 86401
        expired = self.cache.get("usgs")
        self.assertEqual(expired["state"], "unavailable")
        self.assertIsNone(expired["retrieved_at"])
        self.assertEqual(expired["events"], [])
        self.usgs(["recovered"])
        self.ticks += 61
        self.assertEqual(self.cache.get("usgs")["events"][0]["id"], "usgs:recovered")

    def test_old_publication_marks_successful_download_stale(self):
        self.usgs(["old"], offset_hours=-3)
        result = self.cache.get("usgs")
        self.assertEqual(result["state"], "stale")
        self.assertNotEqual(result["retrieved_at"], result["published_at"])

    def test_jma_preserves_source_row_jst_and_missing_magnitude(self):
        self.responses[JMA_BASE+"index.html"] = b"<a href='20261128.html'>old</a><a href='20261129.html'>new</a>"
        self.responses[JMA_BASE+"20261129.html"] = ("<pre>\n"
            "2026 11 29 00:24 50.8  38°52.1'N 141°10.2'E   83     -    岩手県内陸南部\n</pre>").encode()
        result = self.cache.get("jma")
        self.assertEqual(result["edition_date"], "2026-11-29")
        self.assertEqual(result["state"], "fresh")
        event = result["events"][0]
        self.assertEqual(event["id"], "jma:20261129:1")
        self.assertEqual(event["time_utc"], "2026-11-28T15:24:50.800Z")
        self.assertIsNone(event["magnitude"])
        self.assertAlmostEqual(event["latitude"], 38+52.1/60, places=5)
        self.assertEqual(event["place"], "岩手県内陸南部")
        self.assertEqual(event["url"], JMA_BASE+"20261129.html")

    def test_igp_report_keeps_id_and_agency_link(self):
        def read(url):
            self.assertEqual(url.split("?")[0], IGP_LAYER+"/query")
            self.assertEqual(parse_qs(urlsplit(url).query)["resultRecordCount"], ["100"])
            return json.dumps({"type": "FeatureCollection", "exceededTransferLimit": True, "features": [
                {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-75, -10]},
                 "properties": {"code": "2026-818", "objectid": 45, "fechaevento": 1795219759000,
                                "prof": 129, "magnitud": 6.7, "ref": "Junín"}}]}).encode()
        self.cache.read = read
        result = self.cache.get("igp")
        event = result["events"][0]
        self.assertEqual((event["latitude"], event["longitude"], event["depth_km"]), (-10, -75, 129))
        self.assertEqual(event["url"], "https://ultimosismo.igp.gob.pe/evento/2026-0818")
        self.assertEqual(event["agency_report_code"], "2026-818")
        self.assertEqual(event["time_utc"], "2026-11-21T00:09:19.000Z")
        self.assertIsNone(result["published_at"])
        self.assertIs(result["source_has_more"], True)
        self.assertEqual(result["selection_limit"], 100)
        self.assertEqual(result["state"], "stale")
        self.assertIn("reported origin", result["message"])

    def test_malformed_or_duplicate_collection_does_not_report_empty_success(self):
        self.usgs(["repeat", "repeat"])
        self.assertEqual(self.cache.get("usgs")["state"], "unavailable")
        self.ticks += 61
        self.responses[USGS_URL] = b'{"error":{"message":"bad"}}'
        self.assertEqual(self.cache.get("usgs")["state"], "unavailable")

    def test_invalid_source_never_triggers_external_request(self):
        with self.assertRaises(ValueError):
            self.cache.get("https://example.org")
        self.assertEqual(self.requested, [])

    def test_parallel_requests_coalesce(self):
        self.usgs(["one"])
        self.waiting = threading.Event()
        release = threading.Event()
        def wait_for_read(url):
            self.waiting.set()
            self.assertTrue(release.wait(3))
            return self.read(url)
        self.cache.read = wait_for_read
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(self.cache.get, "usgs") for _ in range(5)]
            self.assertTrue(self.waiting.wait(3))
            release.set()
            self.assertEqual([f.result()["count"] for f in futures], [1]*5)
        self.assertEqual(self.requested, [USGS_URL])


@unittest.skipUnless(os.environ.get("SZL_TEST_LIVE_CATALOGUES") == "1", "requires public provider access")
class ExternalProviderConformance(unittest.TestCase):
    def test_public_endpoints_and_cached_results(self):
        cache = CatalogueCache()
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = dict(zip(("usgs", "jma", "igp"), pool.map(cache.get, ("usgs", "jma", "igp"))))
        for source, result in results.items():
            with self.subTest(source=source):
                self.assertIn(result["state"], {"fresh", "stale"})
                self.assertIsNotNone(result["retrieved_at"])
                self.assertLessEqual(result["count"], result["total_count"])
                self.assertEqual(result["count"], len(result["events"]))
                self.assertEqual(result, cache.get(source))
                for event in result["events"]:
                    self.assertTrue(event["url"].startswith("https://"))
                    self.assertTrue(event["time_utc"].endswith("Z"))
        self.assertIsNotNone(results["usgs"]["published_at"])
        self.assertIsNotNone(results["jma"]["edition_date"])
        self.assertIsNone(results["igp"]["published_at"])
        self.assertLessEqual(results["igp"]["total_count"], 100)
