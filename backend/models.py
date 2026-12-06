from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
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

EXPENSE_CATEGORIES = [Category.HOUSING, Category.FOOD, Category.TRANSPORT, Category.UTILITIES,
                      Category.HEALTH, Category.ENTERTAINMENT, Category.EDUCATION, Category.OTHER]

INCOME_CATEGORIES = [Category.SALARY, Category.FREELANCE, Category.GIFT, Category.INVESTMENTS, Category.OTHER]


def category_name(category: Category | str) -> str:
    return category.value if isinstance(category, Category) else category


def parse_category(name: str) -> Category | str:
    cleaned = name.strip()
    try:
        return Category(cleaned)
    except ValueError:
        if not cleaned:
            raise ValueError("La categoría no puede quedar vacía.")
        return cleaned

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

    def verify_password(self, pw: str) -> bool:
        try:
            scheme, rounds, salt_hex, expected = self.password_hash.split("$")
            if scheme != "pbkdf2_sha256":
                return False
            actual = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
            return hmac.compare_digest(actual.hex(), expected)
        except (ValueError, TypeError) as exc:
            raise ValueError("El hash de contraseña no tiene un formato válido.") from exc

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
                "account_type": self.account_type.value, "balance": self.balance}

@dataclass
class Transaction:
    transaction_id: int
    amount: float
    transaction_type: TransactionType
    category: Category | str
    account_id: int
    description: str = ""
    occurred_on: date = field(default_factory=date.today)

    def __post_init__(self) -> None:
        Account._validate_amount(self.amount)
        if isinstance(self.occurred_on, str):
            self.occurred_on = date.fromisoformat(self.occurred_on)
        if isinstance(self.category, str):
            try:
                self.category = Category(self.category)
            except ValueError:
                self.category = self.category.strip()

    def get_summary(self) -> str:
        label = "Ingreso" if self.transaction_type is TransactionType.INCOME else "Gasto"
        return f"{label} de ${self.amount:.2f} en {category_name(self.category)} ({self.occurred_on.isoformat()})"

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.transaction_id, "transaction_id": self.transaction_id,
                "amount": self.amount, "kind": self.transaction_type.value,
                "transaction_type": self.transaction_type.value, "category": category_name(self.category),
                "account_id": self.account_id, "description": self.description,
                "occurred_on": self.occurred_on.isoformat()}

