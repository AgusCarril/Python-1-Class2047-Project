# FinTrack Pro - Test Cases

The actual results below are based on the submitted backend unit-test run. Command:

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend -p "test_finance.py" -v
```

**Execution summary:** 15 tests ran; 15 passed; 0 failed.

| Test Case ID | Test case description | Input | Expected output | Actual output | Status |
| --- | --- | --- | --- | --- | --- |
| TC-01 | Register a user and initialize their finance data | Ana, `ana@example.com`, valid password | User is created with a checking account and default expense budgets | User ID 1, checking account, and all default expense budgets were created | Pass |
| TC-02 | Validate account deposits and withdrawals | Deposit 25; withdraw 7; also try 0, -5, infinity, and NaN | Invalid amounts raise `ValueError`; final balance is 18 | Invalid amounts were rejected; final balance was 18 | Pass |
| TC-03 | Calculate monthly totals and category spending | Income 2000; Food expense 85.50 in December 2026 | Income 2000, expenses 85.50, net balance 1914.50, Food spending 85.50 | All totals and Food budget spending matched the expected values | Pass |
| TC-04 | Persist transactions through a reload | Add income 50, create a new manager using the same SQLite file | Transaction and balance remain available | Reloaded account balance was 50 and the transaction was present | Pass |
| TC-05 | Reject a category that conflicts with transaction type | Add Food as an income category | Operation raises a category/type validation error | `ValueError` was raised because Food does not match the income type | Pass |
| TC-06 | Keep custom categories isolated between users | Add custom expense category Pets to one user | Category persists for its owner only; duplicate name is rejected | Pets persisted for the owner, was absent for the other user, and duplicate creation was rejected | Pass |
| TC-07 | Prevent deletion of a category used by a transaction | Add a 42 expense in custom category Pets, then delete Pets | Deletion is rejected and expense total remains 42 | Deletion raised `ValueError`; expense total remained 42 | Pass |
| TC-08 | Edit a transaction and persist the corrected balance | Change a 100 expense into a 60 income | Balance becomes 60 and the edit remains after reload | Balance was 60; the Refund transaction remained after reload | Pass |
| TC-09 | Enforce transaction ownership | User A creates a transaction; User B requests or deletes it | User B sees no transaction and cannot delete it | User B received an empty list; delete returned false; User A's transaction remained | Pass |
| TC-10 | Roll back a failed user registration | Register using a persistence service that raises an exception | Exception is surfaced and no partial user/account remains | `PersistenceError` was raised; user and account collections were empty | Pass |

The remaining five passing tests cover password hashing and verification, budget persistence, legacy database migration, profile validation, transaction ID uniqueness under concurrency, and transaction persistence.

