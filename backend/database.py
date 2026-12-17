from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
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
    _engine_kwargs.update({"pool_size": 5, "max_overflow": 10})
    # Enforce TLS on Supabase PostgreSQL connections when sslmode is not
    # already specified in DATABASE_URL.
    if "supabase.com" in DATABASE_URL.lower() and "sslmode=" not in DATABASE_URL.lower():
        _engine_kwargs["connect_args"] = {"sslmode": "require"}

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
