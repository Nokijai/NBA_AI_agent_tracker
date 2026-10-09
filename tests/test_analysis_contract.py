"""Lightweight fixture sanity test; schema itself is draft 2020-12 JSON Schema."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

class ContractTest(unittest.TestCase):
    def test_fixture_has_contract_keys(self):
        schema = json.loads((ROOT / "packages/contracts/analysis.schema.json").read_text())
        fixture = json.loads((ROOT / "fixtures/mock-analysis.json").read_text())
        for key in schema["required"]:
            self.assertIn(key, fixture)
        self.assertEqual(fixture["schemaVersion"], schema["properties"]["schemaVersion"]["const"])

    def test_mock_has_no_official_claims(self):
        fixture = json.loads((ROOT / "fixtures/mock-analysis.json").read_text())
        self.assertIsNone(fixture["assets"]["renderedVideo"])
        for event in fixture["events"]:
            self.assertIn("MOCK", event["description"])
            self.assertTrue(all(e["source"] != "official" for e in event["evidence"]))

if __name__ == "__main__":
    unittest.main()
