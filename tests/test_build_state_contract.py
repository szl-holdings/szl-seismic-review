"""Offline tests for explicit publisher build-state admission."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "deployment_verification_build_state",
    Path(__file__).resolve().parents[1] / "scripts/verify_deployment.py",
)
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
SHA = "a" * 40


class StaticReadReached(Exception):
    """Sentinel: build binding accepted, next static check reached."""


class Reader:
    def __init__(self, build):
        self.build = build

    def json(self, url):
        if url == probe.HUB:
            return {"id": probe.SPACE, "host": probe.HOST, "sha": "b" * 40,
                    "runtime": {"sha": "b" * 40, "stage": "RUNNING"}}
        if url == probe.HOST + "/api/build-info":
            return {"build": self.build, "evidence_class": "DECLARED",
                    "receipt_minted": False, "source_repository": probe.REPOSITORY}
        raise AssertionError("Unexpected endpoint")

    def read(self, url):
        raise StaticReadReached()


class BuildStateContract(unittest.TestCase):
    def check(self, build, expected):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in ("models/japan_assoc_logistic_v1.json",
                         "models/receipts/train-0001.json", "data/source_manifest.json"):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps({}), encoding="utf-8")
            (root / "data/japan_panel.csv").write_text("panel_id\n", encoding="utf-8")
            with self.assertRaises(expected):
                probe.verify(SHA, Reader(build), {"checks": []}, root=root)

    def test_missing_build_state_is_blocked(self):
        self.check({"revision": SHA}, probe.VerificationError)

    def test_unknown_build_state_is_blocked(self):
        self.check({"revision": SHA, "state": "UNKNOWN"}, probe.VerificationError)

    def test_observed_build_state_reaches_next_check(self):
        self.check({"revision": SHA, "state": "OBSERVED"}, StaticReadReached)
