# Delta Spec: ledger

## ADDED Requirements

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
