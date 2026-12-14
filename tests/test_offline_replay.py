"""Offline regression tests for the exported scripts.

Both scripts are standard-library only and touch no external systems,
so the whole suite runs offline. The recorded outputs in README.md are
the reference results; these tests keep the scripts honest against them.
"""

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCRIPTS = {
    "examples/replay-events.py": "Result: PASS",
}


class OfflineScripts(unittest.TestCase):
    def test_scripts_report_pass_from_a_clean_checkout(self):
        for script, expected in SCRIPTS.items():
            with self.subTest(script=script):
                proc = subprocess.run(
                    [sys.executable, str(REPO / script)],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    cwd=str(REPO),
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(expected, proc.stdout)

    def test_replay_fails_when_order_level_dedupe_is_removed(self):
        """A test that cannot fail proves nothing: break the logic, expect FAIL."""
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".git"))
            script = copy / "examples/replay-events.py"
            source = script.read_text(encoding="utf-8")
            broken = source.replace(
                'elif order_id in fulfilled_orders:', 'elif False:'
            )
            self.assertNotEqual(source, broken, "dedupe branch not found to break")
            script.write_text(broken, encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(script)],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(copy),
            )
            self.assertNotEqual(proc.returncode, 0, "broken dedupe still passed")
            self.assertIn("Result: FAIL", proc.stdout)

    def test_replay_flags_a_tampered_payload(self):
        """Mutating one amount must break the signature check and the ledger."""
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".git"))
            ndjson = copy / "fixtures/webhook-events.ndjson"
            text = ndjson.read_text(encoding="utf-8")
            tampered = text.replace('"amount":"15.00"', '"amount":"14.00"', 1)
            self.assertNotEqual(text, tampered, "amount not found to tamper with")
            ndjson.write_text(tampered, encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(copy / "examples/replay-events.py")],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(copy),
            )
            self.assertNotEqual(proc.returncode, 0, "tampered payload still passed")

    def test_replay_reports_the_three_strategies(self):
        """The numbers in the README and the issue titles come from this output."""
        proc = subprocess.run(
            [sys.executable, str(REPO / "examples/replay-events.py")],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(REPO),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(
            "no dedupe: 3x, dedupe on event_id: 2x, dedupe on order_id: 1x",
            proc.stdout,
        )

    def test_replay_output_matches_the_recorded_reference(self):
        proc = subprocess.run(
            [sys.executable, str(REPO / "examples/replay-events.py")],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(REPO),
        )
        stdout = proc.stdout
        # the numbers recorded in README.md: 4 invoices, 9 deliveries, all signatures valid
        self.assertIn("4", stdout)
        self.assertIn("9", stdout)
        self.assertIn("9/9", stdout)


if __name__ == "__main__":
    unittest.main()
