import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from local_server import MOCK_ANALYSIS, as_uuid

class MockContractTest(unittest.TestCase):
    def test_valid_uuid(self):
        self.assertEqual(as_uuid("1f62f2fa-4cf6-427f-aadc-1e5a9cfcf2e5"),
                         "1f62f2fa-4cf6-427f-aadc-1e5a9cfcf2e5")

    def test_bad_uuid(self):
        with self.assertRaises(ValueError):
            as_uuid("../file")

    def test_mock_cannot_be_mistaken_for_analysis(self):
        self.assertIn("MOCK", MOCK_ANALYSIS["summary"])
        self.assertEqual(MOCK_ANALYSIS["overlays"], [])

if __name__ == "__main__":
    unittest.main()
