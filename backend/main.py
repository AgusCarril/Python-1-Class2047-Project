from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr, Field

from finance import (
    Account, AccountType, Category, EXPENSE_CATEGORIES, FinanceManager,
    INCOME_CATEGORIES, PersistenceError, SQLitePersistence, Transaction,
    TransactionType, User,
)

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
manager = FinanceManager(SQLitePersistence(DB_PATH))
oauth = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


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


@app.exception_handler(PersistenceError)
async def handle_persistence_error(_: Request, exc: PersistenceError) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": str(exc)})


def issue_token(user_id: int) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({"sub": str(user_id), "exp": expires}, SECRET_KEY, algorithm=ALGORITHM)


def current_user(token: str = Depends(oauth)) -> dict:
    try:
        user_id = int(jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["sub"])
    except (JWTError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="La sesión expiró o no es válida.") from exc
    user = manager.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="La sesión no es válida.")
    return {"id": user.id, "name": user.username, "email": user.email}


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/auth/register", status_code=201)
def register(payload: Credentials) -> dict:
    if not payload.name or not payload.name.strip():
        raise HTTPException(status_code=422, detail="El nombre es obligatorio para crear una cuenta.")
    user = User(id=0, username=payload.name.strip(), email=payload.email.lower(),
                password_hash=User.hash_password(payload.password))
    try:
        manager.register_user(user)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"access_token": issue_token(user.id), "token_type": "bearer",
            "user": {"id": user.id, "name": user.username, "email": user.email}}


@app.post("/api/auth/login")
def login(payload: Credentials) -> dict:
    user = manager.get_user_by_email(payload.email.lower())
    if user is None:
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
    try:
        valid_password = user.verify_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="No se pudo validar la contraseña guardada.") from exc
    if not valid_password:
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
    return {"access_token": issue_token(user.id), "token_type": "bearer",
            "user": {"id": user.id, "name": user.username, "email": user.email}}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)) -> dict:
    return user


@app.get("/api/categories")
def categories() -> dict:
    return {"expense": [item.value for item in EXPENSE_CATEGORIES],
            "income": [item.value for item in INCOME_CATEGORIES]}


@app.get("/api/transactions")
def list_transactions(month: str | None = None, user: dict = Depends(current_user)) -> list[dict]:
    try:
        result = []
        for item in manager.get_transactions(user["id"], month):
            row = item.to_dict()
            row["user_id"] = user["id"]
            result.append(row)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/transactions", status_code=201)
def create_transaction(payload: TransactionInput, user: dict = Depends(current_user)) -> dict:
    if not payload.description.strip():
        raise HTTPException(status_code=422, detail="La descripción no puede quedar vacía.")
    try:
        kind = TransactionType(payload.kind)
        category = Category(payload.category)
        account = manager.get_account_for_user(user["id"])
        if account is None:
            raise ValueError("No se encontró una cuenta para este usuario.")
        transaction = Transaction(0, payload.amount, kind, category, account.account_id,
                                  payload.description.strip(), payload.occurred_on)
        saved = manager.add_transaction(transaction, user["id"])
        result = saved.to_dict()
        result["user_id"] = user["id"]
        return result
    except (ValueError, StopIteration) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "No se encontró una cuenta para este usuario."
        raise HTTPException(status_code=422, detail=message) from exc


@app.delete("/api/transactions/{transaction_id}", status_code=204)
def delete_transaction(transaction_id: int, user: dict = Depends(current_user)) -> None:
    if not manager.delete_transaction(transaction_id, user["id"]):
        raise HTTPException(status_code=404, detail="No se encontró ese movimiento.")


@app.get("/api/budgets")
def list_budgets(user: dict = Depends(current_user)) -> list[dict]:
    return manager.get_budgets(user["id"])


@app.put("/api/budgets")
def save_budget(payload: BudgetInput, user: dict = Depends(current_user)) -> dict:
    try:
        return manager.save_budget(user["id"], Category(payload.category), payload.monthly_limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/summary")
def summary(month: str | None = None, user: dict = Depends(current_user)) -> dict:
    try:
        return manager.get_summary(user["id"], month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


