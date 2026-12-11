from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import unittest


class HoloAssets(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        marker = attrs.get("data-szl-holo-space-asset")
        if marker in ("style-v2", "script-v2"):
            self.urls[marker] = attrs.get("href" if tag == "link" else "src")


def valid_assets(html, frontend):
    urls = HoloAssets(html).urls
    expected = {"style-v2": "szl-holo-v2.css", "script-v2": "szl-holo-v2.js"}
    return all(
        urls.get(marker)
        and urlsplit(urljoin("http://localhost/", urls[marker])).path == "/assets/" + name
        and not urlsplit(urls[marker]).netloc
        and not urlsplit(urls[marker]).scheme
        and (frontend / name).is_file()
        for marker, name in expected.items()
    )


class HoloAssetTests(unittest.TestCase):
    def setUp(self):
        self.frontend = Path(__file__).resolve().parents[1] / "frontend"
        self.html = (self.frontend / "index.html").read_text(encoding="utf-8")

    def test_actual_entrypoint(self):
        self.assertTrue(valid_assets(self.html, self.frontend))

    def test_relative_script_rejected(self):
        self.assertFalse(valid_assets(self.html.replace('src="/assets/szl-holo-v2.js"', 'src="./szl-holo-v2.js"'), self.frontend))

    def test_relative_stylesheet_rejected(self):
        self.assertFalse(valid_assets(self.html.replace('href="/assets/szl-holo-v2.css"', 'href="./szl-holo-v2.css"'), self.frontend))

    def test_external_asset_rejected(self):
        self.assertFalse(valid_assets(self.html.replace('src="/assets/szl-holo-v2.js"', 'src="https://example.invalid/assets/szl-holo-v2.js"'), self.frontend))
