"""Writer and reader must agree about the serialized byte cap."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import run_receipt


class ReceiptSizeLimitTest(unittest.TestCase):
    def test_writer_and_reader_share_an_inclusive_utf8_byte_limit(self):
        obj = {
            "schema": 1, "run": "test-a", "state": "done",
            "recorded_at": "2026-01-01T00:00:00Z", "note": "résultat",
            "artifacts": [],
        }
        encoded = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "receipt.json"
            with patch.object(run_receipt, "MAX_RECEIPT_BYTES", len(encoded) - 1):
                with self.assertRaisesRegex(ValueError, "exceeds"):
                    run_receipt.write_once(path, obj)
                self.assertEqual(list(path.parent.iterdir()), [])
            with patch.object(run_receipt, "MAX_RECEIPT_BYTES", len(encoded)):
                run_receipt.write_once(path, obj)
                self.assertEqual(path.read_bytes(), encoded)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(run_receipt.main(["status", str(path)]), 0)
