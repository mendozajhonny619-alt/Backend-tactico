import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.learning_validation_r55 import _metric_values, _cluster_bootstrap, self_test

class R55LearningValidationTests(unittest.TestCase):
    def test_self_test(self):
        self.assertTrue(self_test())

    def test_fixture_weighting(self):
        rows = [
            {"fixture_id": "A", "p": .9, "y": 1},
            {"fixture_id": "A", "p": .9, "y": 1},
            {"fixture_id": "B", "p": .1, "y": 0},
        ]
        result = _metric_values(rows)
        self.assertEqual(result["unique_fixtures"], 2)
        self.assertAlmostEqual(result["brier"], .01, places=6)

    def test_bootstrap_reports_cluster_count(self):
        rows = [{"fixture_id": str(i), "p": .7, "y": i % 2} for i in range(6)]
        result = _cluster_bootstrap(rows, reps=25)
        self.assertEqual(result["clusters"], 6)
        self.assertEqual(result["replicates"], 25)

if __name__ == "__main__":
    unittest.main()
