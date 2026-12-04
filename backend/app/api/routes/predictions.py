"""Prediction accuracy (read only)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.data import instruments
from app.db.session import get_db
from app.predictions import service

router = APIRouter(prefix="/predictions", tags=["predictions"])
DbDep = Annotated[Session, Depends(get_db)]


@router.get("/{symbol}/accuracy")
def accuracy(symbol: str, db: DbDep) -> dict:
    try:
        sym = instruments.get(symbol).symbol
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return service.summary(db, sym)
