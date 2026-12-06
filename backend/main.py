from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr, Field

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("FINTRACK_DB", BASE_DIR / "fintrack.db"))
SECRET_KEY = os.getenv("FINTRACK_SECRET", "local-development-key-change-me")
ALGORITHM = "HS256"
TOKEN_MINUTES = 60 * 24

app = FastAPI(title="FinTrack Pro API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("FRONTEND_ORIGINS", "http://localhost:4200").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

oauth = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

CATEGORIES = {
    "expense": ["Vivienda", "Comida", "Transporte", "Servicios", "Salud", "Ocio", "Educación", "Otros"],
    "income": ["Salario", "Freelance", "Regalo", "Inversiones", "Otros"],
}


@contextmanager
def db():
    """Open a short-lived SQLite connection and always close it."""
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except sqlite3.Error as exc:
        connection.rollback()
        raise HTTPException(status_code=500, detail="No se pudo guardar la información.") from exc
    finally:
        connection.close()


def initialize_database() -> None:
    try:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with db() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL CHECK(kind IN ('income','expense')), amount REAL NOT NULL CHECK(amount > 0),
                    category TEXT NOT NULL, description TEXT NOT NULL, occurred_on TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS budgets (
                    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    category TEXT NOT NULL, monthly_limit REAL NOT NULL CHECK(monthly_limit > 0),
                    UNIQUE(user_id, category)
                );
            """)
    except (OSError, sqlite3.Error) as exc:
        raise RuntimeError("No se pudo inicializar la base de datos SQLite.") from exc


initialize_database()


class Credentials(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class TransactionInput(BaseModel):
    kind: Literal["income", "expense"]
    amount: float = Field(gt=0, le=100_000_000)
    category: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=160)
    occurred_on: date


class BudgetInput(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    monthly_limit: float = Field(gt=0, le=100_000_000)


def hash_password(password: str) -> str:
    """Hash account passwords with a salted, deliberately slow standard-library KDF."""
    salt = secrets.token_bytes(16)
    rounds = 310_000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, rounds, salt_hex, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError) as exc:
        raise ValueError("El hash de contraseña almacenado no es válido.") from exc


def issue_token(user_id: int) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({"sub": str(user_id), "exp": expires}, SECRET_KEY, algorithm=ALGORITHM)


def current_user(token: str = Depends(oauth)) -> dict:
    try:
        user_id = int(jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["sub"])
        with db() as connection:
            user = connection.execute("SELECT id, name, email FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise HTTPException(status_code=401, detail="La sesión no es válida.")
        return dict(user)
    except (JWTError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="La sesión expiró o no es válida.") from exc


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/auth/register", status_code=201)
def register(payload: Credentials) -> dict:
    if not payload.name:
        raise HTTPException(status_code=422, detail="El nombre es obligatorio para crear una cuenta.")
    try:
        with db() as connection:
            cursor = connection.execute(
                "INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
                (payload.name.strip(), payload.email.lower(), hash_password(payload.password), datetime.now(timezone.utc).isoformat()),
            )
            user_id = cursor.lastrowid
            for category in CATEGORIES["expense"]:
                connection.execute("INSERT INTO budgets(user_id,category,monthly_limit) VALUES(?,?,?)", (user_id, category, 500 if category in ("Comida", "Transporte") else 1500))

    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Ya existe una cuenta con ese correo.") from exc
    return {"access_token": issue_token(user_id), "token_type": "bearer", "user": {"id": user_id, "name": payload.name.strip(), "email": payload.email.lower()}}


@app.post("/api/auth/login")
def login(payload: Credentials) -> dict:
    try:
        with db() as connection:
            user = connection.execute("SELECT * FROM users WHERE email = ?", (payload.email.lower(),)).fetchone()
        if user is None or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="No se pudo validar la contraseña.") from exc
    return {"access_token": issue_token(user["id"]), "token_type": "bearer", "user": {"id": user["id"], "name": user["name"], "email": user["email"]}}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)) -> dict:
    return user


@app.get("/api/categories")
def categories() -> dict:
    return CATEGORIES


@app.get("/api/transactions")
def list_transactions(month: str | None = None, user: dict = Depends(current_user)) -> list[dict]:
    try:
        with db() as connection:
            query = "SELECT * FROM transactions WHERE user_id = ?"
            params: list = [user["id"]]
            if month:
                datetime.strptime(month, "%Y-%m")
                query += " AND substr(occurred_on,1,7) = ?"
                params.append(month)
            query += " ORDER BY occurred_on DESC, id DESC"
            return [dict(row) for row in connection.execute(query, params).fetchall()]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="El mes debe tener formato AAAA-MM.") from exc


@app.post("/api/transactions", status_code=201)
def create_transaction(payload: TransactionInput, user: dict = Depends(current_user)) -> dict:
    if payload.category not in CATEGORIES[payload.kind]:
        raise HTTPException(status_code=422, detail="Elige una categoría válida para este tipo de movimiento.")
    with db() as connection:
        cursor = connection.execute(
            "INSERT INTO transactions(user_id,kind,amount,category,description,occurred_on) VALUES(?,?,?,?,?,?)",
            (user["id"], payload.kind, payload.amount, payload.category, payload.description.strip(), payload.occurred_on.isoformat()),
        )
        result = connection.execute("SELECT * FROM transactions WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(result)


@app.delete("/api/transactions/{transaction_id}", status_code=204)
def delete_transaction(transaction_id: int, user: dict = Depends(current_user)) -> None:
    with db() as connection:
        cursor = connection.execute("DELETE FROM transactions WHERE id = ? AND user_id = ?", (transaction_id, user["id"]))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="No se encontró ese movimiento.")


@app.get("/api/budgets")
def list_budgets(user: dict = Depends(current_user)) -> list[dict]:
    month = date.today().strftime("%Y-%m")
    with db() as connection:
        rows = connection.execute("""
            SELECT b.category,b.monthly_limit,
            COALESCE(SUM(t.amount),0) AS spent
            FROM budgets b LEFT JOIN transactions t ON t.user_id=b.user_id AND t.category=b.category
              AND t.kind='expense' AND substr(t.occurred_on,1,7)=?
            WHERE b.user_id=? GROUP BY b.id ORDER BY b.category
        """, (month, user["id"])).fetchall()
        return [dict(row) for row in rows]


@app.put("/api/budgets")
def save_budget(payload: BudgetInput, user: dict = Depends(current_user)) -> dict:
    if payload.category not in CATEGORIES["expense"]:
        raise HTTPException(status_code=422, detail="Elige una categoría de gasto válida.")
    with db() as connection:
        connection.execute("""
            INSERT INTO budgets(user_id,category,monthly_limit) VALUES(?,?,?)
            ON CONFLICT(user_id,category) DO UPDATE SET monthly_limit=excluded.monthly_limit
        """, (user["id"], payload.category, payload.monthly_limit))
        return dict(connection.execute("SELECT category,monthly_limit FROM budgets WHERE user_id=? AND category=?", (user["id"], payload.category)).fetchone())


@app.get("/api/summary")
def summary(month: str | None = None, user: dict = Depends(current_user)) -> dict:
    selected_month = month or date.today().strftime("%Y-%m")
    try:
        datetime.strptime(selected_month, "%Y-%m")
        with db() as connection:
            totals = connection.execute("""
                SELECT kind, COALESCE(SUM(amount),0) amount FROM transactions
                WHERE user_id=? AND substr(occurred_on,1,7)=? GROUP BY kind
            """, (user["id"], selected_month)).fetchall()
            categories = connection.execute("""
                SELECT category, SUM(amount) amount FROM transactions WHERE user_id=? AND kind='expense'
                AND substr(occurred_on,1,7)=? GROUP BY category ORDER BY amount DESC
            """, (user["id"], selected_month)).fetchall()
        totals_map = {row["kind"]: row["amount"] for row in totals}
        income, expense = totals_map.get("income", 0), totals_map.get("expense", 0)
        return {"month": selected_month, "income": income, "expense": expense, "balance": income - expense,
                "expense_by_category": [dict(row) for row in categories]}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="El mes debe tener formato AAAA-MM.") from exc





