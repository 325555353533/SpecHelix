from __future__ import annotations

import json
import unittest

from ledgerlite import EXPORT_SCHEMA_VERSION, BudgetExceeded, Ledger


class LedgerExportTests(unittest.TestCase):
    def _sample(self) -> Ledger:
        ledger = Ledger()
        ledger.add_expense(1250, "food", note="lunch")
        ledger.add_expense(300, "transport")
        ledger.set_budget("transport", 5000)
        ledger.set_budget("food", 2000)
        return ledger

    def test_export_is_deterministic_versioned_json(self) -> None:
        ledger = self._sample()
        first = ledger.export_json()
        second = ledger.export_json()
        self.assertEqual(first, second)
        self.assertNotIn("\n", first)
        payload = json.loads(first)
        self.assertEqual(payload["schema_version"], EXPORT_SCHEMA_VERSION)
        self.assertEqual(
            payload["entries"],
            [
                {"amount_cents": 1250, "category": "food", "note": "lunch"},
                {"amount_cents": 300, "category": "transport", "note": ""},
            ],
        )
        self.assertEqual(payload["budgets"], {"food": 2000, "transport": 5000})
        self.assertEqual(list(payload["budgets"]), ["food", "transport"])
        self.assertEqual(ledger.balance_cents(), 1550)
        self.assertIn("note", payload["entries"][0])
        self.assertIn("lunch", first)

    def test_export_then_import_roundtrips_entries_budgets_and_enforcement(self) -> None:
        original = self._sample()
        exported = original.export_json()
        restored = Ledger.from_json(exported)
        self.assertEqual(restored.export_json(), exported)
        self.assertEqual(restored.balance_cents(), 1550)
        self.assertEqual(restored.budget_for("food"), 2000)
        restored.add_expense(750, "food")
        with self.assertRaises(BudgetExceeded) as caught:
            restored.add_expense(1, "food")
        self.assertEqual(caught.exception.attempted_cents, 2001)
        self.assertEqual(restored.balance_cents(), 2300)

    def test_import_rejects_unsupported_schema_versions(self) -> None:
        for version in (2, 0, "1", None, True):
            payload = {"schema_version": version, "entries": [], "budgets": {}}
            with self.subTest(version=version):
                with self.assertRaisesRegex(ValueError, "unsupported ledger schema_version"):
                    Ledger.from_json(json.dumps(payload))

    def test_import_rejects_invalid_json_and_envelope(self) -> None:
        for bad in ("not json", "[]", "null", "{}", '{"schema_version":1,"entries":[]}'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    Ledger.from_json(bad)
        with self.assertRaisesRegex(ValueError, "must be a string"):
            Ledger.from_json(None)  # type: ignore[arg-type]
        missing = {"schema_version": 1, "entries": []}
        with self.assertRaisesRegex(ValueError, "missing required field.*budgets"):
            Ledger.from_json(json.dumps(missing))
        extra = {"schema_version": 1, "entries": [], "budgets": {}, "unknown": True}
        with self.assertRaisesRegex(ValueError, "unexpected field.*unknown"):
            Ledger.from_json(json.dumps(extra))
        with self.assertRaisesRegex(ValueError, "entries must be a list"):
            Ledger.from_json(json.dumps({"schema_version": 1, "entries": {}, "budgets": {}}))
        with self.assertRaisesRegex(ValueError, "budgets must be an object"):
            Ledger.from_json(json.dumps({"schema_version": 1, "entries": [], "budgets": []}))

    def test_import_validates_entries_and_budgets(self) -> None:
        invalid_entry = {
            "schema_version": 1,
            "entries": [{"amount_cents": 100, "category": "food"}],
            "budgets": {},
        }
        with self.assertRaisesRegex(ValueError, "ledger entry 0 missing required field.*note"):
            Ledger.from_json(json.dumps(invalid_entry))
        extra_entry = {
            "schema_version": 1,
            "entries": [{"amount_cents": 100, "category": "food", "note": "", "extra": 1}],
            "budgets": {},
        }
        with self.assertRaisesRegex(ValueError, "ledger entry 0 unexpected field.*extra"):
            Ledger.from_json(json.dumps(extra_entry))
        with self.assertRaisesRegex(ValueError, "ledger entry 0 must be an object"):
            Ledger.from_json(json.dumps({"schema_version": 1, "entries": [1], "budgets": {}}))
        untrimmed_entry = {
            "schema_version": 1,
            "entries": [{"amount_cents": 100, "category": " food ", "note": ""}],
            "budgets": {},
        }
        with self.assertRaisesRegex(ValueError, "category must not have leading or trailing whitespace"):
            Ledger.from_json(json.dumps(untrimmed_entry))
        for bad_amount in (0, -1, True, 1.5):
            payload = {
                "schema_version": 1,
                "entries": [{"amount_cents": bad_amount, "category": "food", "note": ""}],
                "budgets": {},
            }
            with self.subTest(amount=bad_amount):
                with self.assertRaisesRegex(ValueError, "amount_cents must be a positive integer number of cents"):
                    Ledger.from_json(json.dumps(payload))
        bad_budget = {"schema_version": 1, "entries": [], "budgets": {"food": 0}}
        with self.assertRaisesRegex(ValueError, "budget limit_cents must be a positive integer"):
            Ledger.from_json(json.dumps(bad_budget))
        with self.assertRaisesRegex(ValueError, "budget category must be a trimmed string"):
            Ledger.from_json(json.dumps({"schema_version": 1, "entries": [], "budgets": {" ": 10}}))
        with self.assertRaisesRegex(ValueError, "budget category must be a trimmed string"):
            Ledger.from_json(json.dumps({"schema_version": 1, "entries": [], "budgets": {" food ": 10}}))


if __name__ == "__main__":
    unittest.main()
