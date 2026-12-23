import os
from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@lru_cache
def get_engine():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL must be configured")
    return create_engine(database_url, pool_pre_ping=True)


def get_db() -> Generator[Session]:
    with Session(get_engine()) as session:
        yield session
