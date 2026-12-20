"""Loopback-only demo with an isolated, temporary SQLite file and synthetic accounts."""
import os
from pathlib import Path
import secrets

CUSTOMER = "customer@example.com"
WORKER = "worker@example.com"


def configure(folder, web_port=8081):
    # Set before importing any application module, including database and auth.
    from cryptography.fernet import Fernet

    for key in tuple(os.environ):
        if key.startswith(("SUPABASE_", "RAZORPAY_", "GEMINI_", "GROQ_", "SARVAM_")):
            del os.environ[key]
    origins = f"http://localhost:{web_port},http://127.0.0.1:{web_port}"
    os.environ.update(
        PYTHON_DOTENV_DISABLED="1",
        DATABASE_URL="sqlite:///" + (Path(folder).resolve() / "demo.db").as_posix(),
        JWT_SECRET=secrets.token_urlsafe(48),
        BANK_ENCRYPTION_KEY=Fernet.generate_key().decode(),
        ALLOWED_ORIGINS=origins,
        SOCKET_CORS_ORIGINS=origins,
        RATE_LIMITING="1",
    )


def seed(session, password):
    from auth import hash_password
    from models import User, Worker

    session.add(User(full_name="Demo Customer", email=CUSTOMER, city="Hyderabad",
                     hashed_password=hash_password(password)))
    session.add(Worker(full_name="Demo Plumber", email=WORKER, skill="Plumber",
                       hourly_rate=450, availability=True, current_status="available",
                       city="Hyderabad", latitude=17.38, longitude=78.48,
                       hashed_password=hash_password(password)))
    session.commit()


if __name__ == "__main__":
    import uvicorn

    configure(os.environ.pop("WM_DEMO_DIR"), int(os.environ.pop("WM_WEB_PORT")))
    password = os.environ.pop("WM_DEMO_PASSWORD")
    from main import app
    from database import SessionLocal

    with SessionLocal() as session:
        seed(session, password)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.pop("WM_API_PORT")))
