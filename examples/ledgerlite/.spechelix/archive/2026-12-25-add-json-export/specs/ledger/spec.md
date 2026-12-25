# Delta Spec: ledger

## ADDED Requirements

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
