"""Seed-admin script regression tests.

Locks in: the seeded account logs in through the normal /login endpoint with
an 'admin' role claim, re-running the seed is idempotent, and the password is
only overwritten when explicitly requested.
"""
import importlib.util
import os
import sys
import uuid

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from main import app
import database

client = TestClient(app)

# scripts/ is not a package — load seed_admin.py by path. Its module-level
# load_dotenv() never overrides the JWT_SECRET/DATABASE_URL conftest sets.
_SCRIPT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "seed_admin.py"
)
_spec = importlib.util.spec_from_file_location("seed_admin_script", _SCRIPT_PATH)
seed_admin_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_admin_script)


def _uniq_email():
    return f"admin-{uuid.uuid4().hex[:10]}@example.com"


def _login(email, password):
    return client.post("/login", json={"identifier": email, "password": password, "role": "user"})


def _seed(email, password, **kw):
    db = database.SessionLocal()
    try:
        return seed_admin_script.seed_admin(db, email, password, **kw)
    finally:
        db.close()


def test_seed_admin_creates_loginable_admin():
    email = _uniq_email()
    user, created = _seed(email, "strongpass123")
    assert created is True
    assert user.role == "admin"
    assert user.is_active is True

    r = _login(email, "strongpass123")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["role"] == "admin"
    assert body["user"]["email"] == email


def test_seed_admin_idempotent_and_password_preserved():
    email = _uniq_email()
    u1, created1 = _seed(email, "strongpass123")
    u2, created2 = _seed(email, "differentpass456")
    assert created1 is True
    assert created2 is False
    assert u1.id == u2.id

    # Without --reset-password the original password still works and the
    # new one was NOT written.
    assert _login(email, "strongpass123").status_code == 200
    assert _login(email, "differentpass456").status_code == 400


def test_seed_admin_reset_password():
    email = _uniq_email()
    _seed(email, "strongpass123")
    _seed(email, "differentpass456", reset_password=True)
    assert _login(email, "differentpass456").status_code == 200
    assert _login(email, "strongpass123").status_code == 400


def test_seed_admin_main_no_create_all_no_secret_print_and_disposes(monkeypatch, capsys):
    import pytest
    from sqlalchemy.orm import sessionmaker

    email = _uniq_email()
    secret = "CliSuperSecret99!"
    create_all_calls = []
    disposed_engines = []
    closed_sessions = []

    monkeypatch.setattr(
        database.Base.metadata,
        "create_all",
        lambda *a, **kw: create_all_calls.append((a, kw)),
    )
    monkeypatch.setattr(
        seed_admin_script,
        "create_cli_engine",
        lambda: database.engine,
    )
    monkeypatch.setattr(
        seed_admin_script,
        "dispose_engine",
        lambda eng=None: disposed_engines.append(eng),
    )

    orig_sessionmaker = sessionmaker

    def _tracking_sessionmaker(*a, **kw):
        factory = orig_sessionmaker(*a, **kw)

        def _make():
            sess = factory()
            orig_close = sess.close

            def _tracked_close():
                closed_sessions.append(True)
                orig_close()

            sess.close = _tracked_close
            return sess

        return _make

    monkeypatch.setattr(seed_admin_script, "sessionmaker", _tracking_sessionmaker)
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed_admin.py", "--email", email, "--password", secret],
    )

    seed_admin_script.main()
    out = capsys.readouterr().out

    assert create_all_calls == [], "seed_admin.main() must never invoke Base.metadata.create_all()"
    assert secret not in out, "Plaintext password must never be printed to stdout"
    assert email in out
    assert len(closed_sessions) == 1
    assert len(disposed_engines) == 1
    assert _login(email, secret).status_code == 200


def test_seed_admin_main_handles_emaxconnsession_and_disposes(monkeypatch, capsys):
    import pytest
    from sqlalchemy.exc import OperationalError

    disposed_engines = []
    closed_sessions = []

    class _FailingSession:
        def query(self, *a, **kw):
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("FATAL: (EMAXCONNSESSION) max clients reached in session mode"),
            )

        def rollback(self):
            pass

        def close(self):
            closed_sessions.append(True)

    monkeypatch.setattr(seed_admin_script, "create_cli_engine", lambda: "fake_cli_engine")
    monkeypatch.setattr(
        seed_admin_script,
        "sessionmaker",
        lambda *a, **kw: (lambda: _FailingSession()),
    )
    monkeypatch.setattr(
        seed_admin_script,
        "dispose_engine",
        lambda eng=None: disposed_engines.append(eng),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed_admin.py", "--email", _uniq_email(), "--password", "StrongPass123!"],
    )

    with pytest.raises(SystemExit) as exc:
        seed_admin_script.main()

    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "EMAXCONNSESSION" in out
    assert "StrongPass123!" not in out
    assert len(closed_sessions) == 1
    assert disposed_engines == ["fake_cli_engine"]
