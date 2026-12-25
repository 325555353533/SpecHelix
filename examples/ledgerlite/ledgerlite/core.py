"""A deliberately small expense ledger (integer cents only)."""

from __future__ import annotations

import json

EXPORT_SCHEMA_VERSION = 1


class BudgetExceeded(Exception):
    """Raised when recording an expense would exceed its category budget."""

    def __init__(self, category: str, limit_cents: int, attempted_cents: int) -> None:
        self.category = category
        self.limit_cents = limit_cents
        self.attempted_cents = attempted_cents
        super().__init__(
            f"budget exceeded for {category}: limit {limit_cents}, attempted {attempted_cents}"
        )


class Ledger:
    """Record expenses and report a running balance.

    This is the pre-SpecHelix "legacy" behaviour; the first archived change
    codifies it so later changes have a reviewable baseline.
    """

    def __init__(self) -> None:
        self._entries: list[dict[str, object]] = []
        self._budgets: dict[str, int] = {}

    def add_expense(self, amount_cents: int, category: str, note: str = "") -> dict[str, object]:
        if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents <= 0:
            raise ValueError("amount_cents must be a positive integer number of cents")
        if not isinstance(category, str) or not category.strip():
            raise ValueError("category is required")
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        normalized_category = category.strip()
        limit = self._budgets.get(normalized_category)
        if limit is not None:
            attempted = self._category_spend(normalized_category) + amount_cents
            if attempted > limit:
                raise BudgetExceeded(normalized_category, limit, attempted)
        entry: dict[str, object] = {
            "amount_cents": amount_cents,
            "category": normalized_category,
            "note": note,
        }
        self._entries.append(entry)
        return dict(entry)

    def balance_cents(self) -> int:
        return sum(int(entry["amount_cents"]) for entry in self._entries)

    def set_budget(self, category: str, limit_cents: int) -> None:
        if not isinstance(category, str) or not category.strip():
            raise ValueError("category is required")
        if isinstance(limit_cents, bool) or not isinstance(limit_cents, int) or limit_cents <= 0:
            raise ValueError("budget limit_cents must be a positive integer")
        self._budgets[category.strip()] = limit_cents

    def budget_for(self, category: str) -> int | None:
        if not isinstance(category, str):
            return None
        return self._budgets.get(category.strip())

    def _category_spend(self, category: str) -> int:
        return sum(
            int(entry["amount_cents"])
            for entry in self._entries
            if entry["category"] == category
        )

    def export_json(self) -> str:
        """Return a deterministic, versioned JSON snapshot of entries and budgets.

        Privacy note: each entry's ``note`` is exported verbatim. Treat the
        exported snapshot as sensitive as the original ledger.
        """

        payload = {
            "schema_version": EXPORT_SCHEMA_VERSION,
            "entries": [dict(entry) for entry in self._entries],
            "budgets": {category: self._budgets[category] for category in sorted(self._budgets)},
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str) -> Ledger:
        """Validate and rebuild a ledger from an exported JSON snapshot."""

        if not isinstance(text, str):
            raise ValueError("ledger JSON must be a string")
        try:
            payload = json.loads(text)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("ledger JSON is invalid") from exc
        if not isinstance(payload, dict):
            raise ValueError("ledger JSON must be an object")
        required_fields = {"schema_version", "entries", "budgets"}
        missing_fields = sorted(required_fields - set(payload))
        extra_fields = sorted(set(payload) - required_fields)
        if missing_fields or extra_fields:
            parts = []
            if missing_fields:
                parts.append("missing required field(s): " + ", ".join(missing_fields))
            if extra_fields:
                parts.append("unexpected field(s): " + ", ".join(extra_fields))
            raise ValueError("ledger JSON " + "; ".join(parts))
        version = payload["schema_version"]
        if isinstance(version, bool) or not isinstance(version, int) or version != EXPORT_SCHEMA_VERSION:
            raise ValueError("unsupported ledger schema_version")
        raw_entries = payload["entries"]
        raw_budgets = payload["budgets"]
        if not isinstance(raw_entries, list):
            raise ValueError("ledger JSON entries must be a list")
        if not isinstance(raw_budgets, dict):
            raise ValueError("ledger JSON budgets must be an object")

        ledger = cls()
        entry_fields = {"amount_cents", "category", "note"}
        for index, item in enumerate(raw_entries):
            if not isinstance(item, dict):
                raise ValueError(f"ledger entry {index} must be an object")
            missing = sorted(entry_fields - set(item))
            extra = sorted(set(item) - entry_fields)
            if missing or extra:
                parts = []
                if missing:
                    parts.append("missing required field(s): " + ", ".join(missing))
                if extra:
                    parts.append("unexpected field(s): " + ", ".join(extra))
                raise ValueError(f"ledger entry {index} " + "; ".join(parts))
            category = item["category"]
            if isinstance(category, str) and category != category.strip():
                raise ValueError("ledger entry category must not have leading or trailing whitespace")
            ledger.add_expense(item["amount_cents"], item["category"], item["note"])
        for category, limit_cents in raw_budgets.items():
            if not isinstance(category, str) or category != category.strip():
                raise ValueError("ledger budget category must be a trimmed string")
            ledger.set_budget(category, limit_cents)
        return ledger
