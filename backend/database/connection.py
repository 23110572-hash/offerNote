"""Database engine, session factory and shared column types."""

from collections.abc import Iterator
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, MetaData, Numeric, create_engine
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

from app.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ExactDecimal(TypeDecorator):
    """Exact decimal storage as PostgreSQL NUMERIC(38, 12); values are never converted to floats."""

    impl = Numeric(38, 12)
    cache_ok = True

    def process_bind_param(self, value, dialect: Dialect):
        if value is None:
            return None
        return Decimal(value)

    def process_result_value(self, value, dialect: Dialect):
        if value is None:
            return None
        return Decimal(value)


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetimes, always stored and returned in UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect: Dialect):
        if value is not None and value.tzinfo is None:
            raise ValueError("Naive datetime; use timezone-aware UTC datetimes")
        return value

    def process_result_value(self, value, dialect: Dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


class Base(DeclarativeBase):
    # Named constraints keep PostgreSQL constraint names stable.
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


def _make_engine():
    settings = get_settings()
    # No pre-ping: it costs one extra network round trip per request. Connections are recycled
    # before Neon's pooler drops idle ones, and a dropped connection is retried by the pool.
    return create_engine(settings.database_url, pool_recycle=240, pool_size=5, max_overflow=5,
                         connect_args={"connect_timeout": 15})


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
