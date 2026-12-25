# Delta Spec: ledger

## MODIFIED Requirements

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
