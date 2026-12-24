from decimal import Decimal
from typing import Generator
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from models import Account, SessionLocal, Transfer, init_db

app = FastAPI(title="Banking Fixture App", version="0.1.0")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class CreateAccountRequest(BaseModel):
    owner: str = Field(min_length=1)
    initial_balance: Decimal = Field(ge=Decimal("0.00"))


class TransferRequest(BaseModel):
    from_account_id: str
    to_account_id: str
    amount: Decimal = Field(gt=Decimal("0.00"))


@app.post("/accounts", status_code=201)
def create_account(req: CreateAccountRequest, db: Session = Depends(get_db)) -> dict:
    account = Account(id=str(uuid4()), owner=req.owner, balance=req.initial_balance)
    db.add(account)
    db.commit()
    db.refresh(account)
    return {"id": account.id, "owner": account.owner, "balance": str(account.balance)}


@app.get("/accounts/{account_id}")
def get_account(account_id: str, db: Session = Depends(get_db)) -> dict:
    account = db.get(Account, account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    return {"id": account.id, "owner": account.owner, "balance": str(account.balance)}


@app.post("/transfer", status_code=201)
def transfer_funds(req: TransferRequest, db: Session = Depends(get_db)) -> dict:
    # Intentionally naive: no Idempotency-Key header, no row-level locking,
    # and no immutable audit/ledger entry.
    if req.from_account_id == req.to_account_id:
        raise HTTPException(status_code=400, detail="Cannot transfer to the same account")

    sender = db.get(Account, req.from_account_id)
    receiver = db.get(Account, req.to_account_id)
    if not sender or not receiver:
        raise HTTPException(status_code=404, detail="Account not found")

    if sender.balance < req.amount:
        raise HTTPException(status_code=400, detail="Insufficient funds")

    sender.balance -= req.amount
    receiver.balance += req.amount

    tx = Transfer(
        id=str(uuid4()),
        from_account_id=sender.id,
        to_account_id=receiver.id,
        amount=req.amount,
        status="completed",
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)

    return {
        "transfer_id": tx.id,
        "from_account_id": tx.from_account_id,
        "to_account_id": tx.to_account_id,
        "amount": str(tx.amount),
        "status": tx.status,
    }