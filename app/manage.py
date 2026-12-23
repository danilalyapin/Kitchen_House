"""Local operator command: python -m app.manage promote email@example.com"""
import argparse
from sqlalchemy import select
from app.database import SessionLocal, init_db
from app.models import User


def change_role(email: str, role: str) -> bool:
    init_db()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            return False
        user.role = role
        db.commit()
        return True


def main():
    parser = argparse.ArgumentParser(description="Управление ролями Kitchen House")
    parser.add_argument("command", choices=["promote", "demote"])
    parser.add_argument("email")
    args = parser.parse_args()
    if not change_role(args.email, "admin" if args.command == "promote" else "customer"):
        parser.exit(1, "Пользователь не найден. Сначала зарегистрируйтесь.\n")
    print("Роль успешно изменена. Обновите страницу магазина.")


if __name__ == "__main__":
    main()
