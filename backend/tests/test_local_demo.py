"""Verify that demo startup isolates credentials and creates usable accounts."""
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from auth import verify_password
from local_demo import CUSTOMER, WORKER, seed
from models import Base, User, Worker


def test_demo_ignores_configured_services(tmp_path):
    env = dict(os.environ, DATABASE_URL="unused", JWT_SECRET="unused",
               BANK_ENCRYPTION_KEY="unused", SUPABASE_KEY="unused",
               RAZORPAY_KEY_SECRET="unused", GROQ_API_KEY="unused")
    subprocess.run([sys.executable, "-c", """
from local_demo import configure
from pathlib import Path
import os, sys
configure(sys.argv[1])
assert os.environ["DATABASE_URL"] == "sqlite:///" + (Path(sys.argv[1]) / "demo.db").as_posix()
assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
assert all(os.environ[k] != "unused" for k in ("BANK_ENCRYPTION_KEY", "JWT_SECRET"))
assert all(k not in os.environ for k in ("SUPABASE_KEY", "RAZORPAY_KEY_SECRET", "GROQ_API_KEY"))
""", str(tmp_path)], cwd=Path(__file__).resolve().parents[1], env=env, check=True)


def test_demo_accounts_are_ready_for_search():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session, "fixture-only")
        user = session.scalars(select(User).where(User.email == CUSTOMER)).one()
        worker = session.scalars(select(Worker).where(Worker.email == WORKER)).one()
        assert user.role == "user" and worker.skill == "Plumber"
        assert worker.availability and worker.current_status == "available"
        for account in (user, worker):
            assert verify_password("fixture-only", account.hashed_password)
            assert not verify_password("wrong", account.hashed_password)
    engine.dispose()
