from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)


@lru_cache
def _factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with _factory()() as s:
        yield s


def check_database() -> dict:
    with get_engine().connect() as c:
        version = c.execute(text("select version()")).scalar_one()
        ts = c.execute(
            text("select extversion from pg_extension where extname = 'timescaledb'")
        ).scalar_one_or_none()
        rev = c.execute(text("select version_num from alembic_version")).scalar_one_or_none()
    return {"postgres": version.split(" on ")[0], "timescaledb": ts, "migration": rev}


@contextmanager
def session_scope() -> Iterator[Session]:
    with _factory()() as s:
        yield s
