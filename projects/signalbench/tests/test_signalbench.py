import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

import signalbench as app


class Tests(unittest.TestCase):
    def test_generation_reproducible(self):
        x, y = app.simulate(1000, 73)
        a, b = app.simulate(1000, 73)
        np.testing.assert_array_equal(x, a)
        np.testing.assert_array_equal(y, b)
        self.assertEqual(x.shape, (1000, len(app.FEATURES)))
        self.assertEqual(set(y), {0, 1})

    def test_partitions_are_disjoint_exhaustive_and_ordered(self):
        for n in (1000, 1001, 1002):
            groups = list(app.chronological(n).values())
            self.assertEqual([(s.start, s.stop) for s in groups],
                             [(0, int(0.6 * n)), (int(0.6 * n), int(0.8 * n)), (int(0.8 * n), n)])
            self.assertEqual([i for s in groups for i in range(s.start, s.stop)], list(range(n)))

    def test_threshold_and_confusion(self):
        scores = np.array([0.1, 0.2, 0.8, 0.9])
        y = np.array([0, 0, 1, 1])
        cutoff = app.select_threshold(y, scores)
        self.assertAlmostEqual(cutoff, 0.8)
        metrics = app.evaluate(y, scores, cutoff)
        self.assertEqual(metrics["confusion"], dict(tn=2, fp=0, fn=0, tp=2))
        self.assertEqual(metrics["average_precision"], 1.0)

    def test_report_is_reproducible_except_timings(self):
        a, b = app.run(2000, 73, 1), app.run(2000, 73, 1)
        for report in (a, b):
            del report["timings_seconds"]
            for m in report["test_metrics"].values():
                self.assertEqual(sum(m["confusion"].values()), report["split"]["test"]["rows"])
        self.assertEqual(a, b)

    def test_cli_success_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "nested" / "run.json"
            cmd = [sys.executable, "-m", "signalbench", "--out", str(out), "--events"]
            ok = subprocess.run([*cmd, "1000"], check=True, capture_output=True, text=True)
            self.assertIn("gradient_boosting", ok.stdout)
            self.assertTrue(json.loads(out.read_text(encoding="utf-8"))["synthetic"])
            self.assertEqual(subprocess.run([*cmd, "999"], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
