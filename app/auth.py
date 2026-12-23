"""Password hashes, session cookies and form protection."""
import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import User, UserSession

SESSION_COOKIE = "kh_session"
CSRF_COOKIE = "kh_csrf"
SESSION_TTL = 7 * 24 * 3600
ITERATIONS = 600_000
SECURE_COOKIE = os.getenv("KH_SECURE_COOKIES", "0") == "1"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, count, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256" or int(count) != ITERATIONS:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(count))
        return hmac.compare_digest(digest, bytes.fromhex(expected))
    except (ValueError, TypeError):
        return False


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(request: Request, db: Session) -> User | None:
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token or len(token) > 100:
        return None
    return db.scalar(select(User).join(UserSession, UserSession.user_id == User.id).where(
        UserSession.token_hash == digest_token(token),
        UserSession.expires_at > int(time.time()),
    ))


def revoke_session(request: Request, db: Session) -> None:
    token = request.cookies.get(SESSION_COOKIE, "")
    if token and len(token) <= 100:
        db.execute(delete(UserSession).where(UserSession.token_hash == digest_token(token)))


def create_session(request: Request, db: Session, user: User, response) -> None:
    revoke_session(request, db)
    db.execute(delete(UserSession).where(UserSession.expires_at <= int(time.time())))
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=digest_token(token), user_id=user.id, expires_at=int(time.time()) + SESSION_TTL))
    db.commit()
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL, httponly=True,
                        secure=SECURE_COOKIE, samesite="lax", path="/")


def check_csrf(request: Request, csrf: str) -> None:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not cookie or len(csrf) > 100 or not hmac.compare_digest(cookie.encode(), csrf.encode()):
        raise HTTPException(403, "Недействительный токен формы. Обновите страницу.")
