"""Training JSON is byte-reproducible across Windows and Linux.

These tests use small synthetic objects, never the research panel or an external model.
"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import train_model


class TrainingPortableBytesTest(unittest.TestCase):
    def test_json_writer_emits_exact_utf8_lf_bytes(self):
        item = {"zeta": [1, 2], "alpha": "line\ntext"}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.json"
            train_model.write_json_lf(target, item)
            expected = (json.dumps(item, indent=2, sort_keys=True) + "\n").encode("utf-8")
            self.assertEqual(target.read_bytes(), expected)
            self.assertNotIn(b"\r\n", target.read_bytes())
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), item)

    def test_chained_receipt_hashes_canonical_model_bytes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(train_model, "ROOT", Path(tmp)):
            model = Path(tmp) / "models" / "japan_assoc_logistic_v1.json"
            model.parent.mkdir(parents=True)
            train_model.write_json_lf(model, {"fixture": "synthetic", "value": 0.5})
            receipt_path = train_model.write_training_receipt(
                {"source_sha256": {"synthetic.csv": "a" * 64},
                 "evaluation": {"roc_auc_oof": 0.75}},
                model, 0.3,
            )
            raw = receipt_path.read_bytes()
            receipt = json.loads(raw)
            unsigned = {k: v for k, v in receipt.items() if k != "receipt_sha256"}
            self.assertNotIn(b"\r\n", raw)
            self.assertEqual(receipt["sequence"], 1)
            self.assertEqual(receipt["model_sha256"], hashlib.sha256(model.read_bytes()).hexdigest())
            self.assertEqual(receipt["receipt_sha256"],
                             hashlib.sha256(train_model.canonical_json(unsigned)).hexdigest())
            self.assertEqual(receipt["signature_status"], "UNSIGNED")
            self.assertEqual(receipt["key_trust"], "UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
