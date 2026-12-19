from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL is not set in backend/.env. "
        "Point it at your Postgres/Supabase database (or a sqlite:/// URL for local dev)."
    )

# SQLite engines don't accept the pool_size/max_overflow kwargs used for
# Postgres, so only pass them for real server databases.
_is_sqlite = DATABASE_URL.startswith("sqlite")
_engine_kwargs = {
    "pool_pre_ping": True,   # validate connection before use; drops dead ones
    "pool_recycle": 300,     # recycle connections older than 5 minutes
}
if not _is_sqlite:
    # Keep per-process pool headroom well below Supabase Session Pooler's
    # 15-client ceiling so reloads, CLI scripts, and DB tools don't hit EMAXCONNSESSION.
    _pool_size = max(1, int(os.getenv("DB_POOL_SIZE", "3")))
    _max_overflow = max(0, int(os.getenv("DB_MAX_OVERFLOW", "4")))
    _engine_kwargs.update({
        "pool_size": _pool_size,
        "max_overflow": _max_overflow,
        "pool_timeout": 10,
    })
    # Enforce TLS on Supabase PostgreSQL connections when sslmode is not
    # already specified in DATABASE_URL.
    _connect_args = {"connect_timeout": 10}
    if "supabase.com" in DATABASE_URL.lower() and "sslmode=" not in DATABASE_URL.lower():
        _connect_args["sslmode"] = "require"
    _engine_kwargs["connect_args"] = _connect_args

engine = create_engine(DATABASE_URL, **_engine_kwargs)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_cli_engine():
    """Create a short-lived non-pooled engine for one-off CLI scripts.

    Uses NullPool on server databases so CLI scripts open at most one
    connection and close it immediately when the session/engine is disposed.
    """
    cli_kwargs = {"pool_pre_ping": True}
    if not _is_sqlite:
        cli_kwargs["poolclass"] = NullPool
        connect_args = {"connect_timeout": 10}
        if "supabase.com" in DATABASE_URL.lower() and "sslmode=" not in DATABASE_URL.lower():
            connect_args["sslmode"] = "require"
        cli_kwargs["connect_args"] = connect_args
    cli_engine = create_engine(DATABASE_URL, **cli_kwargs)
    if _is_sqlite:
        @event.listens_for(cli_engine, "connect")
        def _set_cli_sqlite_pragma(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return cli_engine


def dispose_engine(target_engine=None):
    """Dispose SQLAlchemy connection pool cleanly."""
    (target_engine or engine).dispose()
