# FinTrack Pro

Personal finance app for COP 2047. The frontend uses Angular, the API uses Python and FastAPI, and users, accounts, transactions, and budgets are stored in SQLite.

## Requirements

- Python 3.11 or later
- Node.js 22.22.3 or later and npm

## Start the backend

In PowerShell:

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn main:app --reload
```

The API runs at `http://localhost:8000`; interactive API documentation is available at `http://localhost:8000/docs`. SQLite creates `backend/fintrack.db` automatically.

For deployments, set `FINTRACK_SECRET` to a private random key. `FINTRACK_DB` changes the database path, and `FRONTEND_ORIGINS` accepts a comma-separated list of frontend origins.

## Start the Angular frontend

In a separate terminal:

```powershell
cd frontend
npm ci
npm start
```

Open `http://localhost:4201` and create an account. Keep the backend running in the other terminal.

## Classes and structure

`backend/models.py` contains `User`, `Account`, `Transaction`, and the `AccountType`, `TransactionType`, and `Category` enums. `backend/finance.py` contains `FinanceManager`, the `IPersistence` interface, and its `SQLitePersistence` implementation. `backend/main.py` connects these classes to the API.

## Tests

From the project root (or activate the backend virtual environment first):

```powershell
py -3 -m unittest discover -s backend -p "test_finance.py" -v
```

The tests cover amount validation, registration, password handling, balances, summaries, budgets, data isolation, concurrency, and migration from the previous relational database format.

