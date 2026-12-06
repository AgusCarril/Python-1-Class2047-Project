from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr, Field

from finance import FinanceManager, PersistenceError, SQLitePersistence
from models import Category, EXPENSE_CATEGORIES, INCOME_CATEGORIES, Transaction, TransactionType, User, parse_category

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("FINTRACK_DB", BASE_DIR / "fintrack.db"))
SECRET_KEY = os.getenv("FINTRACK_SECRET", "local-development-key-change-me")
ALGORITHM = "HS256"
TOKEN_MINUTES = 60 * 24

app = FastAPI(title="FinTrack Pro API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "FRONTEND_ORIGINS", "http://localhost:4200,http://localhost:4201"
    ).split(","),
    allow_origin_regex=os.getenv(
        "FRONTEND_ORIGIN_REGEX", r"https?://(localhost|127\.0\.0\.1):42\d{2}"
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
manager = FinanceManager(SQLitePersistence(DB_PATH))
oauth = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


class Credentials(BaseModel):
    name: str | None = Field(default=None, max_length=80)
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


class CategoryInput(BaseModel):
    kind: Literal["income", "expense"]
    name: str = Field(min_length=2, max_length=40)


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
        raise HTTPException(status_code=401, detail="Your session has expired or is invalid.") from exc
    user = manager.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Your session is invalid.")
    return {"id": user.id, "name": user.username, "email": user.email}


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/auth/register", status_code=201)
def register(payload: Credentials) -> dict:
    if not payload.name or not payload.name.strip():
        raise HTTPException(status_code=422, detail="Name is required to create an account.")
    if len(payload.name.strip()) < 2:
        raise HTTPException(status_code=422, detail="Name must contain at least two characters.")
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
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    try:
        valid_password = user.verify_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="Could not verify the stored password.") from exc
    if not valid_password:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    return {"access_token": issue_token(user.id), "token_type": "bearer",
            "user": {"id": user.id, "name": user.username, "email": user.email}}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)) -> dict:
    return user


@app.get("/api/categories")
def categories() -> dict:
    return {"expense": [item.value for item in EXPENSE_CATEGORIES],
            "income": [item.value for item in INCOME_CATEGORIES]}


@app.get("/api/user/categories")
def user_categories(user: dict = Depends(current_user)) -> dict[str, list[str]]:
    return manager.get_categories(user["id"])


@app.post("/api/user/categories", status_code=201)
def create_category(payload: CategoryInput, user: dict = Depends(current_user)) -> dict:
    try:
        return manager.add_category(user["id"], payload.kind, payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.delete("/api/user/categories/{kind}/{name}", status_code=204, response_class=Response)
def remove_category(kind: Literal["income", "expense"], name: str, user: dict = Depends(current_user)) -> Response:
    try:
        if not manager.delete_category(user["id"], kind, name):
            raise HTTPException(status_code=404, detail="Category was not found.")
        return Response(status_code=204)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/transactions")
def list_transactions(month: str | None = None, user: dict = Depends(current_user)) -> list[dict]:
    try:
        result = []
        for item in manager.get_transactions_for_user(user["id"], month):
            row = item.to_dict()
            row["user_id"] = user["id"]
            result.append(row)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/transactions", status_code=201)
def create_transaction(payload: TransactionInput, user: dict = Depends(current_user)) -> dict:
    if not payload.description.strip():
        raise HTTPException(status_code=422, detail="Description cannot be empty.")
    try:
        kind = TransactionType(payload.kind)
        category = parse_category(payload.category)
        account = manager.get_account_for_user(user["id"])
        if account is None:
            raise ValueError("No account was found for this user.")
        transaction = Transaction(0, payload.amount, kind, category, account.account_id,
                                  payload.description.strip(), payload.occurred_on)
        saved = manager.add_transaction(transaction)
        result = saved.to_dict()
        result["user_id"] = user["id"]
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.put("/api/transactions/{transaction_id}")
def update_transaction(transaction_id: int, payload: TransactionInput, user: dict = Depends(current_user)) -> dict:
    if not payload.description.strip():
        raise HTTPException(status_code=422, detail="Description cannot be empty.")
    try:
        category = parse_category(payload.category)
        account = manager.get_account_for_user(user["id"])
        if account is None:
            raise HTTPException(status_code=404, detail="User account was not found.")
        updated = Transaction(transaction_id, payload.amount, TransactionType(payload.kind), category,
                              account.account_id, payload.description.strip(), payload.occurred_on)
        saved = manager.update_transaction(transaction_id, user["id"], updated)
        if saved is None:
            raise HTTPException(status_code=404, detail="Transaction was not found.")
        result = saved.to_dict()
        result["user_id"] = user["id"]
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/transactions/{transaction_id}", status_code=204, response_class=Response)
def delete_transaction(transaction_id: int, user: dict = Depends(current_user)) -> Response:
    if not manager.delete_transaction(transaction_id, user["id"]):
        raise HTTPException(status_code=404, detail="Transaction was not found.")
    return Response(status_code=204)


@app.get("/api/budgets")
def list_budgets(month: str | None = None, user: dict = Depends(current_user)) -> list[dict]:
    try:
        return manager.get_budgets(user["id"], month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.put("/api/budgets")
def save_budget(payload: BudgetInput, user: dict = Depends(current_user)) -> dict:
    try:
        category = parse_category(payload.category)
        return manager.save_budget(user["id"], category, payload.monthly_limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/summary")
def summary(month: str | None = None, user: dict = Depends(current_user)) -> dict:
    try:
        return manager.get_summary(user["id"], month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc



