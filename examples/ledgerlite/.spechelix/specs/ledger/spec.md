# Capability: ledger

## Requirements

### FR-001 Record positive expenses
`Ledger.add_expense` MUST record a positive integer amount (in cents) under a trimmed non-empty category and optional string note, return the stored entry, and include it in `balance_cents`.

#### AC-001.1 Expense appears in balance
- **Given** an empty ledger
- **When** 1250 cents is recorded under " food " with note "lunch" and 300 cents under "transport" without a note
- **Then** the first call returns the normalized entry with category "food" and note "lunch", and the balance is 1550 cents

### FR-002 Reject invalid expense entries
The ledger MUST reject non-positive or non-integer amounts, blank or non-string categories, and non-string notes without changing the balance. Invalid amounts MUST raise a ValueError whose message names `amount_cents` and explains that a positive integer number of cents is required.

#### AC-002.1 Invalid amounts are rejected with a unit-specific message
- **Given** an empty ledger
- **When** an amount of 0, -5, 12.5, True, or "100" is submitted
- **Then** a ValueError with "amount_cents must be a positive integer number of cents" is raised and the balance stays 0

#### AC-002.2 Invalid category or note is rejected
- **Given** an empty ledger
- **When** a blank category, None category, or non-string note is submitted with a positive amount
- **Then** a ValueError is raised, the message identifies the invalid field, and the balance stays 0

### FR-003 Enforce category budgets atomically
The ledger MUST allow a positive integer budget to be set per trimmed category and MUST reject any new expense that would make that category's cumulative spend exceed its budget, leaving both entries and budgets unchanged when it rejects.

#### AC-003.1 Expenses up to the budget are recorded
- **Given** a ledger with a food budget of 1000 cents
- **When** expenses of 600 and 400 cents are recorded for food
- **Then** both are accepted and the balance is 1000 cents

#### AC-003.2 An expense above the budget is rejected without side effects
- **Given** a ledger with a food budget of 1000 cents and an existing food expense of 800 cents
- **When** another food expense of 300 cents is attempted
- **Then** BudgetExceeded reports category food, limit 1000, attempted 1100, the balance stays 800 cents, and other categories remain unaffected

### FR-004 Reject invalid budgets
The ledger MUST reject non-positive or non-integer budget limits and blank or non-string categories with a ValueError, without changing existing budgets.

#### AC-004.1 Invalid budget values are rejected
- **Given** a ledger with no budgets
- **When** a budget is set with a limit of 0, -1, 12.5, True, "100", or None, or with a blank/None category
- **Then** a ValueError names the invalid field and no budget is stored

### FR-005 Export deterministic versioned ledger JSON
The ledger MUST export a JSON snapshot containing exactly `schema_version` (integer 1), `entries`, and `budgets`, preserving entry insertion order and budget categories sorted by name, serialized deterministically without modifying the ledger.

#### AC-005.1 Repeated exports are identical and include schema, entries, and sorted budgets
- **Given** a ledger with a food expense of 1250 cents (note "lunch"), a transport expense of 300 cents, and budgets of 2000 for food and 5000 for transport
- **When** `export_json()` is called twice
- **Then** both strings are identical compact JSON with schema_version 1, entries in insertion order, budgets ordered food then transport, and the balance remains 1550 cents

### FR-006 Import validated ledger JSON
The ledger MUST reconstruct a usable ledger from an exported snapshot by validating the envelope, schema version, entries, and budgets with the same rules as `add_expense` and `set_budget`; invalid input MUST raise ValueError.

#### AC-006.1 Valid snapshot round-trips and keeps budget enforcement
- **Given** any valid ledger snapshot produced by `export_json()`
- **When** it is imported with `Ledger.from_json`
- **Then** re-exporting yields the identical string, balances and budgets match, and adding an expense beyond a restored budget raises BudgetExceeded without changing the balance

#### AC-006.2 Invalid snapshots and unsupported versions are rejected
- **Given** input that is not valid JSON, has the wrong envelope, uses a schema_version other than integer 1, contains an invalid entry, or contains an invalid budget
- **When** `Ledger.from_json` is called
- **Then** a ValueError with a field-specific message is raised and no partially built ledger is returned
