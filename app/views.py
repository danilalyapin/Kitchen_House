from pathlib import Path
from fastapi import Request
from fastapi.templating import Jinja2Templates
from app.auth import current_user
from app.database import SessionLocal
from sqlalchemy import select, func
from app.models import CartItem
from app.images import product_photo
from app.shop import money, local_date, available, DELIVERY_LABELS, STATUS_LABELS


def account_context(request: Request):
    with SessionLocal() as db:
        user = current_user(request, db)
        account = {"name": user.name, "email": user.email, "role": user.role} if user else None
        count = db.scalar(select(func.coalesce(func.sum(CartItem.quantity), 0)).where(CartItem.user_id == user.id)) if user else 0
    return {"account": account, "csrf": request.state.csrf, "cart_count": count}


templates = Jinja2Templates(
    directory=Path(__file__).resolve().parent / "templates",
    context_processors=[account_context],
)

templates.env.filters.update(money=money, local_date=local_date)
templates.env.globals.update(product_photo=product_photo, available=available, delivery_labels=DELIVERY_LABELS, status_labels=STATUS_LABELS)
