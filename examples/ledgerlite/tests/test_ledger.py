from __future__ import annotations

import unittest

from ledgerlite import BudgetExceeded, Ledger


class LedgerBaselineTests(unittest.TestCase):
    def test_records_expense_and_reports_balance(self) -> None:
        ledger = Ledger()
        stored = ledger.add_expense(1250, " food ", note="lunch")
        self.assertEqual(stored, {"amount_cents": 1250, "category": "food", "note": "lunch"})
        ledger.add_expense(300, "transport")
        self.assertEqual(ledger.balance_cents(), 1550)

    def test_rejects_non_positive_or_non_integer_amount(self) -> None:
        ledger = Ledger()
        for bad in (0, -5, 12.5, True, "100"):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "amount_cents must be a positive integer number of cents"):
                    ledger.add_expense(bad, "food")  # type: ignore[arg-type]
        self.assertEqual(ledger.balance_cents(), 0)

    def test_rejects_blank_category_and_non_string_note(self) -> None:
        ledger = Ledger()
        for bad in ("", "   ", None):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "category is required"):
                    ledger.add_expense(100, bad)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "note must be a string"):
            ledger.add_expense(100, "food", note=42)  # type: ignore[arg-type]
        self.assertEqual(ledger.balance_cents(), 0)


class CategoryBudgetTests(unittest.TestCase):
    def test_expense_within_budget_is_recorded(self) -> None:
        ledger = Ledger()
        ledger.set_budget("food", 1000)
        ledger.add_expense(600, "food")
        ledger.add_expense(400, "food")
        self.assertEqual(ledger.balance_cents(), 1000)
        self.assertEqual(ledger.budget_for("food"), 1000)

    def test_expense_exceeding_budget_is_rejected_without_side_effects(self) -> None:
        ledger = Ledger()
        ledger.set_budget("food", 1000)
        ledger.add_expense(800, "food")
        with self.assertRaises(BudgetExceeded) as caught:
            ledger.add_expense(300, "food")
        self.assertEqual(caught.exception.category, "food")
        self.assertEqual(caught.exception.limit_cents, 1000)
        self.assertEqual(caught.exception.attempted_cents, 1100)
        self.assertEqual(ledger.balance_cents(), 800)

    def test_budgets_are_isolated_by_normalized_category(self) -> None:
        ledger = Ledger()
        ledger.set_budget(" food ", 500)
        ledger.add_expense(500, "food")
        ledger.add_expense(900, "transport")
        with self.assertRaises(BudgetExceeded):
            ledger.add_expense(1, " food ")
        self.assertEqual(ledger.balance_cents(), 1400)
        self.assertIsNone(ledger.budget_for("unknown"))

    def test_replacing_budget_applies_to_new_expenses(self) -> None:
        ledger = Ledger()
        ledger.set_budget("food", 500)
        ledger.add_expense(400, "food")
        ledger.set_budget("food", 2000)
        ledger.add_expense(1500, "food")
        self.assertEqual(ledger.balance_cents(), 1900)

    def test_invalid_budget_is_rejected(self) -> None:
        ledger = Ledger()
        for bad in (0, -1, 12.5, True, "100", None):
            with self.subTest(limit=bad):
                with self.assertRaisesRegex(ValueError, "budget limit_cents must be a positive integer"):
                    ledger.set_budget("food", bad)  # type: ignore[arg-type]
        for bad_category in ("", "   ", None):
            with self.subTest(category=bad_category):
                with self.assertRaisesRegex(ValueError, "category is required"):
                    ledger.set_budget(bad_category, 100)  # type: ignore[arg-type]
        self.assertIsNone(ledger.budget_for("food"))
        self.assertEqual(ledger.balance_cents(), 0)


if __name__ == "__main__":
    unittest.main()
