import re
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (SESSION_COOKIE, check_csrf, create_session, current_user,
                      hash_password, revoke_session, verify_password)
from app.models import User, Product, Order
from app.routers.catalog import get_db
from app.views import templates

router = APIRouter()
# Dummy hash keeps password verification work comparable for unknown accounts.
DUMMY_HASH = hash_password("not-a-real-account")


def page(request, template, status=200, **context):
    return templates.TemplateResponse(request=request, name=template, context=context, status_code=status)


@router.get("/register")
def register_form(request: Request, db: Session = Depends(get_db)):
    if current_user(request, db):
        return RedirectResponse("/account", 303)
    return page(request, "register.html")


@router.post("/register")
def register(request: Request, name: str = Form(""), email: str = Form(""),
             password: str = Form(""), confirm: str = Form(""), csrf: str = Form(""),
             db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    if current_user(request, db):
        return RedirectResponse("/account", 303)
    name, email = name.strip(), email.strip().lower()
    error = None
    if not 2 <= len(name) <= 100:
        error = "Имя должно содержать от 2 до 100 символов."
    elif len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        error = "Введите корректный адрес электронной почты."
    elif not 10 <= len(password) <= 128:
        error = "Пароль должен содержать от 10 до 128 символов."
    elif password != confirm:
        error = "Пароли не совпадают."
    elif db.scalar(select(User).where(User.email == email)):
        error = "Аккаунт с таким адресом уже существует."
    if error:
        return page(request, "register.html", 400, error=error, name=name[:100], email=email[:254])
    user = User(name=name, email=email, password_hash=hash_password(password), role="customer")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return page(request, "register.html", 400, error="Аккаунт с таким адресом уже существует.", name=name, email=email)
    response = RedirectResponse("/account", 303)
    create_session(request, db, user, response)
    return response


@router.get("/login")
def login_form(request: Request, db: Session = Depends(get_db)):
    if current_user(request, db):
        return RedirectResponse("/account", 303)
    return page(request, "login.html")


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""),
          csrf: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == email)) if len(email) <= 254 else None
    valid = len(password) <= 128 and verify_password(password, user.password_hash if user else DUMMY_HASH)
    if not user or not valid:
        return page(request, "login.html", 401, error="Неверная почта или пароль.", email=email[:254])
    response = RedirectResponse("/account", 303)
    create_session(request, db, user, response)
    return response


@router.post("/logout")
def logout(request: Request, csrf: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    revoke_session(request, db)
    db.commit()
    response = RedirectResponse("/", 303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/account")
def account(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/login", 303)
    records = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc(), Order.id.desc()).limit(3)).all()
    return page(request, "account.html", orders=records)

