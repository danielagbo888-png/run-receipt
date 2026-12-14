import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "run_receipt.py"

class CLItest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.receipt = self.root / "receipt.json"
        (self.root / "answer #1.txt").write_text("first\n")
    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(CLI), *map(str, args)],
                              capture_output=True, text=True)
    def record(self, *names, **kwargs):
        return self.cli("record", "--root", self.root, "--out", self.receipt,
                        "--run", "demo-1", "--state", kwargs.get("state", "done"), *names)
    def verify(self):
        return self.cli("verify", self.receipt, "--root", self.root)
    def test_roundtrip(self):
        self.assertEqual(self.record("answer #1.txt").returncode, 0)
        self.assertIn("Verified 1", self.verify().stdout)
    def test_same_size_edit(self):
        self.record("answer #1.txt")
        (self.root / "answer #1.txt").write_text("other\n")
        self.assertIn("artifact differs", self.verify().stderr)
    def test_missing(self):
        self.record("answer #1.txt")
        (self.root / "answer #1.txt").unlink()
        self.assertNotEqual(self.verify().returncode, 0)
    def test_traversal(self):
        self.assertNotEqual(self.record("../outside").returncode, 0)
        self.assertFalse(self.receipt.exists())
    def test_symlink(self):
        (self.root / "shortcut").symlink_to(self.root / "answer #1.txt")
        self.assertIn("symlink not allowed", self.record("shortcut").stderr)
    def test_duplicate(self):
        self.assertNotEqual(self.record(*(["answer #1.txt"] * 2)).returncode, 0)
    def test_no_overwrite(self):
        self.record("answer #1.txt")
        original = self.receipt.read_bytes()
        self.assertNotEqual(self.record(state="failed").returncode, 0)
        self.assertEqual(original, self.receipt.read_bytes())
    def test_reported_status_not_verified(self):
        self.record(state="blocked")
        status = json.loads(self.cli("status", self.receipt).stdout)
        self.assertEqual(status["state"], "blocked")
        self.assertIs(status["verified"], False)
    def aged(self, state, as_of, age=60):
        self.record(state=state)
        r = json.loads(self.receipt.read_text())
        r["recorded_at"] = "2026-12-14T05:00:00Z"
        self.receipt.write_text(json.dumps(r))
        result = self.cli("status", self.receipt, "--max-age", age, "--as-of", as_of)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)
    def test_fresh_not_liveness(self):
        r = self.aged("running", "2026-12-14T05:01:00Z")
        self.assertEqual(r["observation"], "recent_claim")
        self.assertEqual(r["live_status"], "unknown")
    def test_stale_not_failed(self):
        r = self.aged("running", "2026-12-14T05:01:01Z")
        self.assertEqual((r["observation"], r["state"]), ("stale_claim", "running"))
    def test_terminal_not_reclassified(self):
        r = self.aged("done", "2026-12-14T06:00:00Z")
        self.assertEqual(r["observation"], "terminal_claim")
        self.assertFalse(r["verified"])
    def test_clock_ahead(self):
        self.assertEqual(self.aged("running", "2026-12-14T04:59:59Z")["observation"],
                         "clock_ahead")

    def test_late_old_attempt_does_not_pass_for_replacement(self):
        self.assertEqual(self.record("answer #1.txt").returncode, 0)
        self.assertEqual(self.verify().returncode, 0)
        for action in ("status", "verify"):
            root = ("--root", self.root) if action == "verify" else ()
            result = self.cli(action, self.receipt, "--expect-run", "demo-2", *root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not expected run 'demo-2'", result.stderr)
    def test_expected_attempt_can_still_verify(self):
        self.assertEqual(self.record("answer #1.txt").returncode, 0)
        result = self.cli("verify", self.receipt, "--root", self.root, "--expect-run", "demo-1")
        self.assertIn("Verified 1", result.stdout)

    def test_invalid_receipt(self):
        self.receipt.write_text("[]")
        self.assertIn("unsupported receipt schema", self.verify().stderr)

if __name__ == "__main__":
    unittest.main()
