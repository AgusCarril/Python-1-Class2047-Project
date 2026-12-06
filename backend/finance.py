from __future__ import annotations

import hashlib
import hmac
import math
import secrets
import sqlite3
from abc import ABC, abstractmethod
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import Enum
from functools import wraps
from pathlib import Path
from threading import RLock
from typing import Any

from models import (
    Account, AccountType, Category, EXPENSE_CATEGORIES, INCOME_CATEGORIES,
    Transaction, TransactionType, User, category_name, parse_category,
)










class PersistenceError(RuntimeError):
    """SQLite could not load or save the finance records."""








class IPersistence(ABC):
    @abstractmethod
    def save(self, data: dict) -> bool:
        """Save the supplied users, accounts, transactions and budgets."""

    @abstractmethod
    def load(self) -> dict:
        """Load all persisted finance data."""


class SQLitePersistence(IPersistence):
    """Relational SQLite implementation of the IPersistence interface."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.executescript("""
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                        email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                    CREATE TABLE IF NOT EXISTS accounts (
                        account_id INTEGER PRIMARY KEY, account_name TEXT NOT NULL,
                        account_type TEXT NOT NULL, balance REAL NOT NULL DEFAULT 0,
                        user_id INTEGER NOT NULL REFERENCES users(id)
                    );
                    CREATE TABLE IF NOT EXISTS transactions (
                        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                        kind TEXT NOT NULL CHECK(kind IN ('income','expense')),
                        amount REAL NOT NULL CHECK(amount > 0), category TEXT NOT NULL,
                        description TEXT NOT NULL, occurred_on TEXT NOT NULL,
                        account_id INTEGER REFERENCES accounts(account_id)
                    );
                    CREATE TABLE IF NOT EXISTS budgets (
                        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                        category TEXT NOT NULL, monthly_limit REAL NOT NULL CHECK(monthly_limit > 0),
                        UNIQUE(user_id, category)
                    );
                    CREATE TABLE IF NOT EXISTS categories (
                        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                        kind TEXT NOT NULL CHECK(kind IN ('income','expense')), name TEXT NOT NULL,
                        UNIQUE(user_id, kind, name)
                    );
                """)
                self._migrate_existing_transactions(connection)
                self._create_missing_accounts(connection)
                connection.commit()
        except (OSError, sqlite3.Error) as exc:
            raise PersistenceError("No se pudo inicializar la base SQLite.") from exc

    @staticmethod
    def _migrate_existing_transactions(connection: sqlite3.Connection) -> None:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(transactions)")}
        if "account_id" not in columns:
            connection.execute("ALTER TABLE transactions ADD COLUMN account_id INTEGER REFERENCES accounts(account_id)")
        if "user_id" not in columns:
            connection.execute("ALTER TABLE transactions ADD COLUMN user_id INTEGER")

    @staticmethod
    def _create_missing_accounts(connection: sqlite3.Connection) -> None:
        users = connection.execute("SELECT id FROM users").fetchall()
        for (user_id,) in users:
            row = connection.execute("SELECT account_id FROM accounts WHERE user_id=? ORDER BY account_id LIMIT 1", (user_id,)).fetchone()
            if row is None:
                net_balance = connection.execute(
                    "SELECT COALESCE(SUM(CASE WHEN kind='income' THEN amount ELSE -amount END),0) FROM transactions WHERE user_id=?",
                    (user_id,),
                ).fetchone()[0]
                cursor = connection.execute(
                    "INSERT INTO accounts(account_name,account_type,balance,user_id) VALUES(?,?,?,?)",
                    ("Cuenta principal", AccountType.CHECKING.value, net_balance, user_id),
                )
                account_id = cursor.lastrowid
            else:
                account_id = row[0]
            connection.execute("UPDATE transactions SET account_id=? WHERE user_id=? AND account_id IS NULL", (account_id, user_id))

    def load(self) -> dict:
        try:
            with closing(sqlite3.connect(self.path)) as connection:
                connection.row_factory = sqlite3.Row
                users = [dict(row) for row in connection.execute("SELECT id,name AS username,email,password_hash FROM users")]
                accounts = [dict(row) for row in connection.execute("SELECT account_id,account_name,account_type,balance,user_id FROM accounts")]
                transactions = [dict(row) for row in connection.execute(
                    "SELECT id AS transaction_id,amount,kind AS transaction_type,category,account_id,description,occurred_on,user_id FROM transactions ORDER BY id")]
                budgets = [dict(row) for row in connection.execute("SELECT user_id,category,monthly_limit FROM budgets")]
                categories = [dict(row) for row in connection.execute("SELECT user_id,kind,name FROM categories")]
            return {"users": users, "accounts": accounts, "transactions": transactions, "budgets": budgets, "categories": categories}
        except (OSError, sqlite3.Error) as exc:
            raise PersistenceError("No se pudieron cargar los datos de SQLite.") from exc

    def save(self, data: dict) -> bool:
        try:
            with closing(sqlite3.connect(self.path)) as connection:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("DELETE FROM transactions")
                connection.execute("DELETE FROM budgets")
                connection.execute("DELETE FROM categories")
                connection.execute("DELETE FROM accounts")
                connection.execute("DELETE FROM users")
                connection.executemany(
                    "INSERT INTO users(id,name,email,password_hash,created_at) VALUES(:id,:username,:email,:password_hash,CURRENT_TIMESTAMP)", data["users"])
                connection.executemany(
                    "INSERT INTO accounts(account_id,account_name,account_type,balance,user_id) "
                    "VALUES(:account_id,:account_name,:account_type,:balance,:user_id)", data["accounts"])
                connection.executemany(
                    "INSERT INTO transactions(id,user_id,kind,amount,category,description,occurred_on,account_id) "
                    "VALUES(:transaction_id,:user_id,:transaction_type,:amount,:category,:description,:occurred_on,:account_id)", data["transactions"])
                connection.executemany(
                    "INSERT INTO budgets(user_id,category,monthly_limit) VALUES(:user_id,:category,:monthly_limit)", data["budgets"])
                connection.executemany(
                    "INSERT INTO categories(user_id,kind,name) VALUES(:user_id,:kind,:name)", data["categories"])
                connection.commit()
            return True
        except (OSError, sqlite3.Error, KeyError, TypeError, ValueError) as exc:
            raise PersistenceError("No se pudieron guardar los datos en SQLite.") from exc


def synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class FinanceManager:
    def __init__(self, persistence_service: IPersistence):
        self._lock = RLock()
        self.users: list[User] = []
        self.accounts: list[Account] = []
        self.transactions: list[Transaction] = []
        self.persistence_service = persistence_service
        self.account_owners: dict[int, int] = {}
        self.budgets: dict[int, dict[str, float]] = {}
        self.categories: dict[int, dict[str, list[str]]] = {}
        self._load_data()

    def _load_data(self) -> None:
        try:
            data = self.persistence_service.load()
            self.users = [User(**item) for item in data.get("users", [])]
            self.accounts = [Account(item["account_id"], item["account_name"],
                                     AccountType(item["account_type"]), item["balance"])
                             for item in data.get("accounts", [])]
            self.account_owners = {item["account_id"]: item["user_id"] for item in data.get("accounts", [])}
            self.categories = {user.id: {
                "expense": [item.value for item in EXPENSE_CATEGORIES],
                "income": [item.value for item in INCOME_CATEGORIES],
            } for user in self.users}
            for row in data.get("categories", []):
                choices = self.categories.setdefault(row["user_id"], {"expense": [], "income": []})[row["kind"]]
                if row["name"] not in choices:
                    choices.append(row["name"])
            self.transactions = [Transaction(
                item["transaction_id"], item["amount"], TransactionType(item["transaction_type"]),
                parse_category(item["category"]), item["account_id"], item["description"], item["occurred_on"])
                for item in data.get("transactions", []) if item["account_id"] is not None]
            for row in data.get("budgets", []):
                self.budgets.setdefault(row["user_id"], {})[row["category"]] = row["monthly_limit"]
        except (KeyError, TypeError, ValueError) as exc:
            raise PersistenceError("Los datos guardados no tienen el formato esperado.") from exc

    @synchronized
    def register_user(self, user: User) -> User:
        if any(existing.email.lower() == user.email.lower() for existing in self.users):
            raise ValueError("Ya existe una cuenta con ese correo.")
        user.id = max((item.id for item in self.users), default=0) + 1
        account_id = max((item.account_id for item in self.accounts), default=0) + 1
        account = Account(account_id, "Cuenta principal", AccountType.CHECKING)
        self.users.append(user)
        self.accounts.append(account)
        self.account_owners[account_id] = user.id
        self.categories[user.id] = {
            "expense": [item.value for item in EXPENSE_CATEGORIES],
            "income": [item.value for item in INCOME_CATEGORIES],
        }
        self.budgets[user.id] = {
            category.value: (500.0 if category in (Category.FOOD, Category.TRANSPORT) else 1500.0)
            for category in EXPENSE_CATEGORIES
        }
        try:
            self.save_all_data()
        except PersistenceError:
            self.users.remove(user)
            self.accounts.remove(account)
            self.account_owners.pop(account_id, None)
            self.categories.pop(user.id, None)
            self.budgets.pop(user.id, None)
            raise
        return user

    @synchronized
    def get_user_by_email(self, email: str) -> User | None:
        return next((user for user in self.users if user.email.lower() == email.lower()), None)

    @synchronized
    def get_user_by_id(self, user_id: int) -> User | None:
        return next((user for user in self.users if user.id == user_id), None)

    @synchronized
    def get_account_for_user(self, user_id: int) -> Account | None:
        return next((account for account in self.accounts
                     if self.account_owners.get(account.account_id) == user_id), None)

    @synchronized
    def add_transaction(self, transaction: Transaction) -> Transaction:
        account = next((item for item in self.accounts if item.account_id == transaction.account_id), None)
        if account is None:
            raise ValueError("No se encontró la cuenta del movimiento.")
        user_id = self.account_owners[transaction.account_id]
        kind = transaction.transaction_type.value
        if category_name(transaction.category) not in self.categories.get(user_id, {}).get(kind, []):
            raise ValueError("La categoría no corresponde al tipo de movimiento de esta cuenta.")
        transaction.transaction_id = max((item.transaction_id for item in self.transactions), default=0) + 1
        if transaction.transaction_type is TransactionType.INCOME:
            account.deposit(transaction.amount)
        else:
            account.withdraw(transaction.amount)
        self.transactions.append(transaction)
        try:
            self.save_all_data()
        except PersistenceError:
            self.transactions.remove(transaction)
            if transaction.transaction_type is TransactionType.INCOME:
                account.withdraw(transaction.amount)
            else:
                account.deposit(transaction.amount)
            raise
        return transaction

    @synchronized
    def update_transaction(self, transaction_id: int, user_id: int, updated: Transaction) -> Transaction | None:
        current = next((item for item in self.transactions if item.transaction_id == transaction_id), None)
        if current is None or self.account_owners.get(current.account_id) != user_id:
            return None
        kind = updated.transaction_type.value
        if category_name(updated.category) not in self.categories.get(user_id, {}).get(kind, []):
            raise ValueError("La categoría no corresponde al tipo de movimiento.")
        account = next(item for item in self.accounts if item.account_id == current.account_id)
        original = (current.amount, current.transaction_type, current.category, current.description,
                    current.occurred_on, account.balance)
        old_change = current.amount if current.transaction_type is TransactionType.INCOME else -current.amount
        new_change = updated.amount if updated.transaction_type is TransactionType.INCOME else -updated.amount
        account.balance += new_change - old_change
        current.amount = updated.amount
        current.transaction_type = updated.transaction_type
        current.category = updated.category
        current.description = updated.description
        current.occurred_on = updated.occurred_on
        try:
            self.save_all_data()
        except PersistenceError:
            (current.amount, current.transaction_type, current.category, current.description,
             current.occurred_on, account.balance) = original
            raise
        return current

    @synchronized
    def get_transactions_for_user(self, user_id: int, month: str | None = None) -> list[Transaction]:
        if month:
            try:
                datetime.strptime(month, "%Y-%m")
            except ValueError as exc:
                raise ValueError("El mes debe tener formato AAAA-MM.") from exc
        return sorted((item for item in self.transactions
                       if self.account_owners.get(item.account_id) == user_id
                       and (month is None or item.occurred_on.strftime("%Y-%m") == month)),
                      key=lambda item: (item.occurred_on, item.transaction_id), reverse=True)

    @synchronized
    def get_categories(self, user_id: int) -> dict[str, list[str]]:
        categories = self.categories.get(user_id)
        if categories is None:
            raise ValueError("No se encontró el usuario.")
        return {kind: list(names) for kind, names in categories.items()}

    @synchronized
    def add_category(self, user_id: int, kind: str, name: str) -> dict[str, str]:
        cleaned = name.strip()
        if kind not in ("income", "expense"):
            raise ValueError("El tipo de categoría debe ser ingreso o gasto.")
        if not 2 <= len(cleaned) <= 40 or "/" in cleaned or "\\" in cleaned:
            raise ValueError("El nombre debe tener entre 2 y 40 caracteres y no incluir barras.")
        categories = self.categories.get(user_id)
        if categories is None:
            raise ValueError("No se encontró el usuario.")
        if any(existing.casefold() == cleaned.casefold() for existing in categories[kind]):
            raise ValueError("Ya existe esa categoría.")
        categories[kind].append(cleaned)
        if kind == "expense":
            self.budgets.setdefault(user_id, {})[cleaned] = 500.0
        try:
            self.save_all_data()
        except PersistenceError:
            categories[kind].remove(cleaned)
            self.budgets.get(user_id, {}).pop(cleaned, None)
            raise
        return {"kind": kind, "name": cleaned}

    @synchronized
    def delete_category(self, user_id: int, kind: str, name: str) -> bool:
        categories = self.categories.get(user_id)
        if categories is None or kind not in categories or name not in categories[kind]:
            return False
        defaults = {item.value for item in (EXPENSE_CATEGORIES if kind == "expense" else INCOME_CATEGORIES)}
        if name in defaults:
            raise ValueError("Las categorías incluidas no se pueden eliminar.")
        account_ids = {account_id for account_id, owner in self.account_owners.items() if owner == user_id}
        if any(item.account_id in account_ids and item.category == name for item in self.transactions):
            raise ValueError("No puedes eliminar una categoría que ya tiene movimientos.")
        categories[kind].remove(name)
        old_budget = self.budgets.get(user_id, {}).pop(name, None)
        try:
            self.save_all_data()
        except PersistenceError:
            categories[kind].append(name)
            if old_budget is not None:
                self.budgets[user_id][name] = old_budget
            raise
        return True

    @synchronized
    def delete_transaction(self, transaction_id: int, user_id: int) -> bool:
        transaction = next((item for item in self.transactions if item.transaction_id == transaction_id), None)
        if transaction is None or self.account_owners.get(transaction.account_id) != user_id:
            return False
        account = next(item for item in self.accounts if item.account_id == transaction.account_id)
        self.transactions.remove(transaction)
        if transaction.transaction_type is TransactionType.INCOME:
            account.withdraw(transaction.amount)
        else:
            account.deposit(transaction.amount)
        try:
            self.save_all_data()
        except PersistenceError:
            self.transactions.append(transaction)
            if transaction.transaction_type is TransactionType.INCOME:
                account.deposit(transaction.amount)
            else:
                account.withdraw(transaction.amount)
            raise
        return True

    @synchronized
    def get_total_balance(self, user_id: int | None = None) -> float:
        return sum(account.get_balance() for account in self.accounts
                   if user_id is None or self.account_owners.get(account.account_id) == user_id)

    @synchronized
    def save_budget(self, user_id: int, category: Category | str, monthly_limit: float) -> dict[str, Any]:
        Account._validate_amount(monthly_limit)
        name = category_name(category)
        if name not in self.categories.get(user_id, {}).get("expense", []):
            raise ValueError("Elige una categoría de gasto válida.")
        previous = self.budgets.setdefault(user_id, {}).get(name)
        self.budgets[user_id][name] = monthly_limit
        try:
            self.save_all_data()
        except PersistenceError:
            if previous is None:
                self.budgets[user_id].pop(name, None)
            else:
                self.budgets[user_id][name] = previous
            raise
        return {"category": name, "monthly_limit": monthly_limit}

    @synchronized
    def get_budgets(self, user_id: int, month: str | None = None) -> list[dict[str, Any]]:
        selected_month = month or date.today().strftime("%Y-%m")
        try:
            datetime.strptime(selected_month, "%Y-%m")
        except ValueError as exc:
            raise ValueError("El mes debe tener formato AAAA-MM.") from exc
        spent: dict[str, float] = {}
        for transaction in self.get_transactions_for_user(user_id, selected_month):
            if transaction.transaction_type is TransactionType.EXPENSE:
                key = category_name(transaction.category)
                spent[key] = spent.get(key, 0.0) + transaction.amount
        return [{"category": category, "monthly_limit": limit, "spent": spent.get(category, 0.0)}
                for category, limit in self.budgets.get(user_id, {}).items()]

    @synchronized
    def get_summary(self, user_id: int, month: str | None = None) -> dict[str, Any]:
        selected_month = month or date.today().strftime("%Y-%m")
        transactions = self.get_transactions_for_user(user_id, selected_month)
        income = sum(item.amount for item in transactions if item.transaction_type is TransactionType.INCOME)
        expenses: dict[str, float] = {}
        for item in transactions:
            if item.transaction_type is TransactionType.EXPENSE:
                name = category_name(item.category)
                expenses[name] = expenses.get(name, 0.0) + item.amount
        expense_total = sum(expenses.values())
        return {"month": selected_month, "income": income, "expense": expense_total,
                "balance": income - expense_total,
                "expense_by_category": [{"category": key, "amount": value}
                                         for key, value in sorted(expenses.items(), key=lambda pair: pair[1], reverse=True)]}

    @synchronized
    def save_all_data(self) -> None:
        data = {
            "users": [asdict(item) for item in self.users],
            "accounts": [{**item.to_dict(), "user_id": self.account_owners[item.account_id]} for item in self.accounts],
            "transactions": [{**item.to_dict(), "user_id": self.account_owners[item.account_id],
                              "transaction_type": item.transaction_type.value, "category": category_name(item.category)}
                             for item in self.transactions],
            "budgets": [{"user_id": user_id, "category": category, "monthly_limit": amount}
                        for user_id, values in self.budgets.items() for category, amount in values.items()],
            "categories": [{"user_id": user_id, "kind": kind, "name": name}
                           for user_id, groups in self.categories.items()
                           for kind, names in groups.items() for name in names
                           if name not in {item.value for item in (EXPENSE_CATEGORIES if kind == "expense" else INCOME_CATEGORIES)}],
        }
        if not self.persistence_service.save(data):
            raise PersistenceError("SQLite informó que no pudo guardar los datos.")



