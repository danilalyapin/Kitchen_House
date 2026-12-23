"""Server-side shopping rules, independent of browser-submitted prices."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import joinedload
from app.models import CartItem

DELIVERY_FEES = {"pickup": 0, "courier": 1500}
DELIVERY_LABELS = {"pickup": "Самовывоз", "courier": "Курьерская доставка"}
STATUS_LABELS = {
    "new": "Новый", "processing": "В обработке", "shipped": "Отправлен",
    "completed": "Выполнен", "cancelled": "Отменён",
}
MAX_QUANTITY = 99


def cart_items(db, user_id):
    return db.scalars(select(CartItem).options(joinedload(CartItem.product))
                      .where(CartItem.user_id == user_id).order_by(CartItem.id)).all()


def available(item):
    return item.product is not None and item.product.is_active and item.product.price >= 0


def subtotal(items):
    return sum(item.product.price * item.quantity for item in items if available(item))


def money(value):
    return f"{value:,}".replace(",", " ") + " ₸"


def local_date(value):
    return datetime.fromtimestamp(value, timezone(timedelta(hours=5))).strftime("%d.%m.%Y %H:%M")
