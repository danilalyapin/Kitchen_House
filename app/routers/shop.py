import re
import time

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.auth import current_user, check_csrf
from app.models import CartItem, Product, Order, OrderItem
from app.routers.catalog import get_db
from app.shop import cart_items, available, subtotal, DELIVERY_FEES, MAX_QUANTITY
from app.views import templates

router = APIRouter()


def redirect(path):
    return RedirectResponse(path, status_code=303)


def page(request, template, status=200, **context):
    return templates.TemplateResponse(request=request, name=template, context=context, status_code=status)


def begin_write(db):
    # Serialize SQLite cart mutations/checkout, including simultaneous submissions.
    db.execute(text("BEGIN IMMEDIATE"))


def cart_context(db, user):
    items = cart_items(db, user.id)
    return dict(items=items, subtotal=subtotal(items),
                can_checkout=bool(items) and all(available(item) for item in items))


def valid_quantity(value):
    if not 1 <= value <= MAX_QUANTITY:
        raise HTTPException(400, "Количество должно быть от 1 до 99.")


@router.get("/cart")
def cart(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return page(request, "cart_guest.html")
    return page(request, "cart.html", **cart_context(db, user))


@router.post("/cart/add/{product_id}")
def add(request: Request, product_id: int, quantity: int = Form(1), csrf: str = Form(""),
        db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    valid_quantity(quantity)
    begin_write(db)
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    product = db.get(Product, product_id)
    if not product or not product.is_active or product.price < 0:
        raise HTTPException(404, "Товар недоступен.")
    item = db.scalar(select(CartItem).where(CartItem.user_id == user.id, CartItem.product_id == product_id))
    if item:
        valid_quantity(item.quantity + quantity)
        item.quantity += quantity
    else:
        db.add(CartItem(user_id=user.id, product_id=product_id, quantity=quantity))
    db.commit()
    return redirect("/cart")


@router.post("/cart/update/{item_id}")
def update(request: Request, item_id: int, quantity: int = Form(...), csrf: str = Form(""),
           db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    valid_quantity(quantity)
    begin_write(db)
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    item = db.scalar(select(CartItem).where(CartItem.id == item_id, CartItem.user_id == user.id))
    if not item:
        raise HTTPException(404, "Позиция не найдена.")
    if not available(item):
        raise HTTPException(400, "Товар недоступен. Удалите его из корзины.")
    item.quantity = quantity
    db.commit()
    return redirect("/cart")


@router.post("/cart/remove/{item_id}")
def remove(request: Request, item_id: int, csrf: str = Form(""), db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    begin_write(db)
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    item = db.scalar(select(CartItem).where(CartItem.id == item_id, CartItem.user_id == user.id))
    if not item:
        raise HTTPException(404, "Позиция не найдена.")
    db.delete(item)
    db.commit()
    return redirect("/cart")


@router.get("/checkout")
def checkout_form(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    ctx = cart_context(db, user)
    if not ctx["can_checkout"]:
        return redirect("/cart")
    return page(request, "checkout.html", **ctx, name=user.name, phone="", address="",
                delivery_method="pickup", delivery_fee=0)


@router.post("/checkout")
def checkout(request: Request, name: str = Form(""), phone: str = Form(""),
             address: str = Form(""), delivery_method: str = Form(""), csrf: str = Form(""),
             db: Session = Depends(get_db)):
    check_csrf(request, csrf)
    begin_write(db)
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    ctx = cart_context(db, user)
    if not ctx["can_checkout"]:
        return redirect("/cart")
    name, phone, address = name.strip(), phone.strip(), address.strip()
    error = ""
    if not 2 <= len(name) <= 100:
        error = "Укажите имя получателя (2–100 символов)."
    elif not re.fullmatch(r"[+0-9 ()-]{7,40}", phone) or not 7 <= sum(c.isdigit() for c in phone) <= 15:
        error = "Укажите корректный номер телефона."
    elif delivery_method not in DELIVERY_FEES:
        error = "Выберите способ получения."
    elif delivery_method == "courier" and not 5 <= len(address) <= 400:
        error = "Укажите адрес доставки (5–400 символов)."
    if error:
        # Keep cart values for rendering; the connection closes after the response.
        return page(request, "checkout.html", 400, **ctx, error=error, name=name[:100],
                    phone=phone[:40], address=address[:400], delivery_method=delivery_method,
                    delivery_fee=DELIVERY_FEES.get(delivery_method, 0))
    fee = DELIVERY_FEES[delivery_method]
    order = Order(user_id=user.id, customer_name=name, phone=phone, delivery_method=delivery_method,
                  address=address if delivery_method == "courier" else "", payment_method="on_receipt",
                  subtotal=ctx["subtotal"], delivery_fee=fee, total=ctx["subtotal"] + fee,
                  status="new", created_at=int(time.time()))
    for item in ctx["items"]:
        order.items.append(OrderItem(product_id=item.product_id, product_name=item.product.name,
                                     unit_price=item.product.price, quantity=item.quantity,
                                     line_total=item.product.price * item.quantity))
        db.delete(item)
    db.add(order)
    db.flush()
    order_id = order.id
    db.commit()
    return redirect(f"/orders/{order_id}")


@router.get("/orders")
def orders(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    records = db.scalars(select(Order).where(Order.user_id == user.id)
                         .order_by(Order.created_at.desc(), Order.id.desc())).all()
    return page(request, "orders.html", orders=records)


@router.get("/orders/{order_id}")
def order_detail(request: Request, order_id: int, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect("/login")
    order = db.scalar(select(Order).options(selectinload(Order.items))
                      .where(Order.id == order_id, Order.user_id == user.id))
    if not order:
        raise HTTPException(404, "Заказ не найден.")
    return page(request, "order.html", order=order)
