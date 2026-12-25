# Delta Spec: ledger

## ADDED Requirements

### FR-001 Record positive expenses
`Ledger.add_expense` MUST record a positive integer amount (in cents) under a trimmed non-empty category and optional string note, return the stored entry, and include it in `balance_cents`.

#### AC-001.1 Expense appears in balance
- **Given** an empty ledger
- **When** 1250 cents is recorded under " food " with note "lunch" and 300 cents under "transport" without a note
- **Then** the first call returns the normalized entry with category "food" and note "lunch", and the balance is 1550 cents

### FR-002 Reject invalid expense entries
The ledger MUST reject non-positive or non-integer amounts, blank or non-string categories, and non-string notes without changing the balance.

#### AC-002.1 Invalid amounts are rejected
- **Given** an empty ledger
- **When** an amount of 0, -5, 12.5, True, or "100" is submitted
- **Then** a ValueError with "amount must be a positive integer" is raised and the balance stays 0

#### AC-002.2 Invalid category or note is rejected
- **Given** an empty ledger
- **When** a blank category, None category, or non-string note is submitted with a positive amount
- **Then** a ValueError is raised, the message identifies the invalid field, and the balance stays 0
