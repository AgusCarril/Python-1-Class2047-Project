from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import sqlite3
from contextlib import closing
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import Enum
from functools import wraps
from threading import RLock
from pathlib import Path
from typing import Any


class AccountType(str, Enum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"


class TransactionType(str, Enum):
    INCOME = "income"
    EXPENSE = "expense"


class Category(str, Enum):
    FOOD = "Comida"
    HOUSING = "Vivienda"
    TRANSPORT = "Transporte"
    UTILITIES = "Servicios"
    HEALTH = "Salud"
    ENTERTAINMENT = "Ocio"
    EDUCATION = "Educación"
    SALARY = "Salario"
    FREELANCE = "Freelance"
    GIFT = "Regalo"
    INVESTMENTS = "Inversiones"
    OTHER = "Otros"


EXPENSE_CATEGORIES = [
    Category.HOUSING, Category.FOOD, Category.TRANSPORT, Category.UTILITIES,
    Category.HEALTH, Category.ENTERTAINMENT, Category.EDUCATION, Category.OTHER,
]
INCOME_CATEGORIES = [
    Category.SALARY, Category.FREELANCE, Category.GIFT, Category.INVESTMENTS, Category.OTHER,
]


class PersistenceError(RuntimeError):
    """Raised when the durable data store cannot read or save application data."""


@dataclass
class User:
    id: int
    username: str
    email: str
    password_hash: str

    @staticmethod
    def hash_password(password: str) -> str:
        salt = secrets.token_bytes(16)
        rounds = 310_000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
        return f"pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}"

    def verify_password(self, password: str) -> bool:
        try:
            scheme, rounds, salt_hex, expected = self.password_hash.split("$")
            if scheme != "pbkdf2_sha256":
                return False
            digest = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds)
            )
            return hmac.compare_digest(digest.hex(), expected)
        except (ValueError, TypeError) as exc:
            raise ValueError("El hash de contraseña almacenado no es válido.") from exc

    def update_profile(self, username: str | None = None, email: str | None = None) -> None:
        if username is not None:
            if not username.strip():
                raise ValueError("El nombre no puede quedar vacío.")
            self.username = username.strip()
        if email is not None:
            if "@" not in email or email.startswith("@") or email.endswith("@"):
                raise ValueError("El correo electrónico no es válido.")
            self.email = email.strip().lower()

    def to_dict(self, include_password: bool = False) -> dict[str, Any]:
        result = {"id": self.id, "username": self.username, "email": self.email}
        if include_password:
            result["password_hash"] = self.password_hash
        return result


@dataclass
class Account:
    account_id: int
    account_name: str
    account_type: AccountType
    balance: float = 0.0
    user_id: int = 0

    @staticmethod
    def _validate_amount(amount: float) -> None:
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("El importe debe ser un número mayor que cero.")

    def deposit(self, amount: float) -> None:
        self._validate_amount(amount)
        self.balance += amount

    def withdraw(self, amount: float) -> None:
        self._validate_amount(amount)
        self.balance -= amount

    def get_balance(self) -> float:
        return self.balance

    def to_dict(self) -> dict[str, Any]:
        return {"account_id": self.account_id, "account_name": self.account_name,
                "account_type": self.account_type.value, "balance": self.balance, "user_id": self.user_id}


@dataclass
class Transaction:
    transaction_id: int
    amount: float
    transaction_type: TransactionType
    category: Category
    account_id: int
    description: str = ""
    occurred_on: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        Account._validate_amount(self.amount)
        if isinstance(self.occurred_on, str):
            self.occurred_on = date.fromisoformat(self.occurred_on)

    def get_summary(self) -> str:
        direction = "Ingreso" if self.transaction_type is TransactionType.INCOME else "Gasto"



        return f"{direction} de ${self.amount:.2f} en {self.category.value} ({self.occurred_on.isoformat()})"

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.transaction_id, "transaction_id": self.transaction_id,
                "amount": self.amount, "kind": self.transaction_type.value,
                "transaction_type": self.transaction_type.value, "category": self.category.value,
                "account_id": self.account_id, "description": self.description,
                "occurred_on": self.occurred_on.isoformat()}


class IPersistence(ABC):
    @abstractmethod
    def save(self, data: dict[str, Any]) -> bool:
        """Persist a complete FinanceManager snapshot."""

    @abstractmethod
    def load(self) -> dict[str, Any]:
        """Load a snapshot, returning an empty structure for a new database."""



class SQLitePersistence(IPersistence):
    """Small SQLite-backed snapshot store for this single-user-scale project."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as connection:
                connection.execute("CREATE TABLE IF NOT EXISTS finance_state (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
                connection.commit()
        except (OSError, sqlite3.Error) as exc:
            raise PersistenceError("No se pudo inicializar SQLite.") from exc

    def save(self, data: dict[str, Any]) -> bool:
        try:
            payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            with closing(sqlite3.connect(self.path)) as connection:
                connection.execute(
                    "INSERT INTO finance_state(id,payload) VALUES(1,?) "
                    "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload", (payload,)
                )
                connection.commit()
            return True
        except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
            raise PersistenceError("No se pudieron guardar los datos en SQLite.") from exc


    def load(self) -> dict[str, Any]:
        try:
            with closing(sqlite3.connect(self.path)) as connection:
                row = connection.execute("SELECT payload FROM finance_state WHERE id=1").fetchone()
            if row is None:
                return {}
            payload = json.loads(row[0])
            if not isinstance(payload, dict):
                raise ValueError("El estado guardado debe ser un objeto.")
            return payload
        except (OSError, sqlite3.Error, json.JSONDecodeError, ValueError) as exc:
            raise PersistenceError("No se pudieron cargar los datos de SQLite.") from exc


def synchronized(method):
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper



class FinanceManager:
    def __init__(self, persistence_service: IPersistence):
        self._lock = RLock()
        self.persistence_service = persistence_service
        self.users: list[User] = []
        self.accounts: list[Account] = []
        self.transactions: list[Transaction] = []
        self.budgets: dict[str, dict[str, float]] = {}
        self._load_all_data()

    def _load_all_data(self) -> None:
        state = self.persistence_service.load()
        try:
            self.users = [User(**item) for item in state.get("users", [])]
            self.accounts = [Account(**{**item, "account_type": AccountType(item["account_type"])}) for item in state.get("accounts", [])]
            self.transactions = [Transaction(**{
                **item, "transaction_type": TransactionType(item["transaction_type"]),
                "category": Category(item["category"]), "occurred_on": date.fromisoformat(item["occurred_on"]),
            }) for item in state.get("transactions", [])]
            self.budgets = state.get("budgets", {})
        except (KeyError, TypeError, ValueError) as exc:
            raise PersistenceError("Los datos guardados no tienen el formato esperado.") from exc

    @synchronized
    def get_account_for_user(self, user_id: int) -> Account | None:
        return next((item for item in self.accounts if item.user_id == user_id), None)


    @synchronized
    def register_user(self, user: User) -> User:
        if any(existing.email.lower() == user.email.lower() for existing in self.users):
            raise ValueError("Ya existe una cuenta con ese correo.")
        old_counts = (len(self.users), len(self.accounts))
        user.id = max((item.id for item in self.users), default=0) + 1
        account = Account(
            account_id=max((item.account_id for item in self.accounts), default=0) + 1,
            account_name="Cuenta principal", account_type=AccountType.CHECKING, user_id=user.id,
        )
        self.users.append(user)
        self.accounts.append(account)
        self.budgets[str(user.id)] = {
            category.value: (500.0 if category in (Category.FOOD, Category.TRANSPORT) else 1500.0)
            for category in EXPENSE_CATEGORIES
        }
        try:
            self.save_all_data()
        except PersistenceError:
            del self.users[old_counts[0]:]
            del self.accounts[old_counts[1]:]
            self.budgets.pop(str(user.id), None)
            raise
        return user

    @synchronized
    def get_user_by_email(self, email: str) -> User | None:
        return next((user for user in self.users if user.email.lower() == email.lower()), None)

    @synchronized
    def get_user_by_id(self, user_id: int) -> User | None:
        return next((user for user in self.users if user.id == user_id), None)

    @synchronized
    def add_transaction(self, transaction: Transaction, user_id: int) -> Transaction:
        account = next((item for item in self.accounts if item.account_id == transaction.account_id and item.user_id == user_id), None)
        if account is None:
            raise ValueError("No se encontró una cuenta para este usuario.")
        allowed = INCOME_CATEGORIES if transaction.transaction_type is TransactionType.INCOME else EXPENSE_CATEGORIES
        if transaction.category not in allowed:
            raise ValueError("La categoría no corresponde al tipo de movimiento.")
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
    def get_transactions(self, user_id: int, month: str | None = None) -> list[Transaction]:
        if month:
            try:
                datetime.strptime(month, "%Y-%m")
            except ValueError as exc:
                raise ValueError("El mes debe tener formato AAAA-MM.") from exc
        account_ids = {item.account_id for item in self.accounts if item.user_id == user_id}
        return sorted(
            (item for item in self.transactions if item.account_id in account_ids and (month is None or item.occurred_on.strftime("%Y-%m") == month)),
            key=lambda item: (item.occurred_on, item.transaction_id), reverse=True,
        )

    @synchronized
    def delete_transaction(self, transaction_id: int, user_id: int) -> bool:
        transaction = next((item for item in self.transactions if item.transaction_id == transaction_id), None)
        if transaction is None:
            return False
        account = next((item for item in self.accounts if item.account_id == transaction.account_id and item.user_id == user_id), None)
        if account is None:
            return False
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
        return sum(account.get_balance() for account in self.accounts if user_id is None or account.user_id == user_id)

    @synchronized
    def get_budgets(self, user_id: int, month: str | None = None) -> list[dict[str, Any]]:
        selected_month = month or date.today().strftime("%Y-%m")
        try:
            datetime.strptime(selected_month, "%Y-%m")
        except ValueError as exc:
            raise ValueError("El mes debe tener formato AAAA-MM.") from exc
        spent: dict[str, float] = {}
        for item in self.get_transactions(user_id, selected_month):
            if item.transaction_type is TransactionType.EXPENSE:
                spent[item.category.value] = spent.get(item.category.value, 0.0) + item.amount
        return [{"category": category, "monthly_limit": limit, "spent": spent.get(category, 0.0)}
                for category, limit in self.budgets.get(str(user_id), {}).items()]

    @synchronized
    def save_budget(self, user_id: int, category: Category, monthly_limit: float) -> dict[str, Any]:
        Account._validate_amount(monthly_limit)
        if category not in EXPENSE_CATEGORIES:
            raise ValueError("Elige una categoría de gasto válida.")
        user_key = str(user_id)
        previous = self.budgets.setdefault(user_key, {}).get(category.value)
        self.budgets[user_key][category.value] = monthly_limit
        try:
            self.save_all_data()
        except PersistenceError:
            if previous is None:
                self.budgets[user_key].pop(category.value, None)
            else:
                self.budgets[user_key][category.value] = previous
            raise
        return {"category": category.value, "monthly_limit": monthly_limit}

    @synchronized
    def get_summary(self, user_id: int, month: str | None = None) -> dict[str, Any]:
        selected_month = month or date.today().strftime("%Y-%m")
        try:
            datetime.strptime(selected_month, "%Y-%m")
        except ValueError as exc:
            raise ValueError("El mes debe tener formato AAAA-MM.") from exc
        income = expense = 0.0
        by_category: dict[str, float] = {}
        for item in self.get_transactions(user_id, selected_month):
            if item.transaction_type is TransactionType.INCOME:
                income += item.amount
            else:
                expense += item.amount
                by_category[item.category.value] = by_category.get(item.category.value, 0.0) + item.amount
        return {"month": selected_month, "income": income, "expense": expense,
                "balance": income - expense,
                "expense_by_category": [{"category": name, "amount": value}
                                         for name, value in sorted(by_category.items(), key=lambda pair: pair[1], reverse=True)]}

    @synchronized
    def save_all_data(self) -> bool:
        data = {
            "users": [asdict(user) for user in self.users],
            "accounts": [account.to_dict() for account in self.accounts],
            "transactions": [{"transaction_id": item.transaction_id, "amount": item.amount,
                              "transaction_type": item.transaction_type.value, "category": item.category.value,
                              "account_id": item.account_id, "description": item.description,
                              "occurred_on": item.occurred_on.isoformat()} for item in self.transactions],
            "budgets": self.budgets,
        }
        return self.persistence_service.save(data)


