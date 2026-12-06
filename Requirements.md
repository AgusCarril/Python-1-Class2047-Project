# FinTrack Pro - Functional Requirements

## Project purpose

FinTrack Pro is a personal finance application for recording income and expenses, tracking monthly budgets, and reviewing financial summaries. It was developed for COP 2047 using a Python/FastAPI backend, an Angular frontend, and local SQLite persistence.

## Functional requirements

| ID | Requirement |
| --- | --- |
| FR-01 | A visitor can create an account using a name, email address, and password. |
| FR-02 | A registered user can sign in and access only their own finance data. |
| FR-03 | A signed-in user can record income or expenses with a positive amount, category, description, and date. |
| FR-04 | A signed-in user can view, edit, and delete their transactions. |
| FR-05 | The system updates the account balance when a transaction is added, edited, or deleted. |
| FR-06 | A user can view monthly income, expenses, net cash flow, recent activity, and expense totals by category. |
| FR-07 | A user can view and update monthly spending limits for expense categories and see how much has been spent. |
| FR-08 | A user can add custom income and expense categories. A category cannot be deleted while it is in use, and built-in categories cannot be deleted. |
| FR-09 | A user can filter transactions by month and transaction type. |
| FR-10 | The system validates input and reports understandable errors for invalid amounts, dates, categories, credentials, and duplicate records. |
| FR-11 | User records, accounts, transactions, budgets, and custom categories persist in SQLite after the application restarts. |

## Quality requirements

- Passwords are stored as salted hashes; sessions use signed authentication tokens.
- The backend checks ownership before returning or changing a user's transactions.
- Python logic is organized into classes and modules and uses exceptions for validation and persistence failures.
- The Angular interface communicates with the FastAPI API and supports desktop and mobile layouts.
- Monetary values must be finite and greater than zero.

## Scope note

The original proposal describes a cloud database. The submitted implementation uses a local SQLite database to keep the course project small and runnable without external services. The Angular client is an additional user interface; the Python API and finance classes contain the core project logic.

