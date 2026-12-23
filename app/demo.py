"""Explicit local-only coursework demonstration; never use for production."""
import os
from pathlib import Path

DEMO_EMAIL = "admin@kitchenhouse.local"
DEMO_PASSWORD = "KitchenHouse2026!"


def configure_demo() -> Path:
    """Isolate classroom data before importing the application's modules."""
    folder = Path(__file__).resolve().parent.parent / ".demo"
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["KH_DATABASE_URL"] = "sqlite:///" + (folder / "kitchen_house.db").as_posix()
    os.environ["KH_UPLOAD_DIR"] = str(folder / "uploads")
    os.environ["KH_SECURE_COOKIES"] = "0"
    return folder


def ensure_demo_admin() -> None:
    from sqlalchemy import select

    from app.auth import hash_password, verify_password
    from app.database import SessionLocal, init_db
    from app.models import User

    init_db()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
        if user is None:
            db.add(User(name="Администратор", email=DEMO_EMAIL,
                        password_hash=hash_password(DEMO_PASSWORD), role="admin"))
        else:
            user.role = "admin"
            if not verify_password(DEMO_PASSWORD, user.password_hash):
                user.password_hash = hash_password(DEMO_PASSWORD)
        db.commit()


def main() -> None:
    configure_demo()
    ensure_demo_admin()
    from app.main import app
    import uvicorn

    print("Kitchen House - local coursework demo")
    print(f"Login: {DEMO_EMAIL}")
    print(f"Password: {DEMO_PASSWORD}")
    print("Open http://127.0.0.1:8000/login")
    print("This demo account is public; never expose this server on the network.")
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
