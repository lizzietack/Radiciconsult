"""The paper account (read only). Orders are placed by the paper worker from approved decisions, never by
an API call, and nothing here can reach a broker."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.paper import service

router = APIRouter(prefix="/paper", tags=["paper"])
DbDep = Annotated[Session, Depends(get_db)]


@router.get("/account")
def account(db: DbDep) -> dict:
    return service.view(db)


@router.get("/positions")
def positions(
    db: DbDep,
    status: Literal["open", "closed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict]:
    return service.positions(db, status, limit)


@router.get("/orders")
def orders(db: DbDep, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict]:
    return service.orders(db, limit)


@router.get("/performance")
def performance(db: DbDep) -> dict:
    return service.performance(db)
