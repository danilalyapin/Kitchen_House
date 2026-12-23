"""Administrator-only catalog and order management."""
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Request, File, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload, selectinload

from app.auth import current_user, check_csrf
from app.models import Category, Product, Order, User
from app.routers.catalog import get_db
from app.shop import STATUS_LABELS
from app.views import templates
from app.images import store_photo, UPLOAD_DIR, UPLOAD_RE

router = APIRouter(prefix="/admin")


def admin_db(request: Request, db: Session = Depends(get_db)):
    # The same database transaction checks authorization and performs writes.
    if request.method == "POST":
        db.execute(text("BEGIN IMMEDIATE"))
    user = current_user(request, db)
    if not user:
        raise HTTPException(303, headers={"Location": "/login"})
    if user.role != "admin":
        raise HTTPException(403, "Доступ разрешён только администраторам.")
    return db


def page(request, template, section, code=200, **context):
    return templates.TemplateResponse(request=request, name=template, status_code=code,
                                      context={"section": section, **context})


def redirect(path):
    return RedirectResponse("/admin" + path, status_code=303)


@router.get("")
def dashboard(request: Request, db: Session = Depends(admin_db)):
    count = lambda model: db.scalar(select(func.count(model.id)))
    active_count = db.scalar(select(func.count(Product.id)).where(Product.is_active.is_(True)))
    new_count = db.scalar(select(func.count(Order.id)).where(Order.status == "new"))
    completed_sum = db.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(Order.status == "completed"))
    recent = db.scalars(select(Order).order_by(Order.created_at.desc(), Order.id.desc()).limit(5)).all()
    return page(request, "admin.html", "dashboard", user_count=count(User), product_count=count(Product),
                category_count=count(Category), active_count=active_count, order_count=count(Order),
                new_count=new_count, completed_sum=completed_sum, orders=recent)


@router.get("/products")
def products(request: Request, q: str = "", state: str = "", db: Session = Depends(admin_db)):
    stmt = select(Product).options(joinedload(Product.category)).order_by(Product.id.desc())
    if state in {"active", "inactive"}:
        stmt = stmt.where(Product.is_active.is_(state == "active"))
    records = db.scalars(stmt).all()
    query = q.strip().casefold()
    if query:
        records = [p for p in records if query in p.name.casefold() or query in (p.description or "").casefold()]
    return page(request, "admin_products.html", "products", products=records, q=q, state=state)


def product_form(request, db, product=None, values=None, error=None):
    if values is None:
        values = dict(name=product.name, description=product.description or "", price=product.price,
                      category_id=product.category_id, is_active=product.is_active) if product else dict(
                          name="", description="", price="", category_id="", is_active=True)
    categories = db.scalars(select(Category).order_by(Category.name)).all()
    return page(request, "admin_product_form.html", "products", 400 if error else 200,
                product=product, values=values, categories=categories, error=error)


@router.get("/products/new")
def new_product(request: Request, db: Session = Depends(admin_db)):
    return product_form(request, db)


@router.get("/products/{product_id}/edit")
def edit_product(request: Request, product_id: int, db: Session = Depends(admin_db)):
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(404, "Товар не найден.")
    return product_form(request, db, product)


def save_product(request, db, product, name, description, price, category_id, is_active):
    name, description = name.strip(), description.strip()
    values = dict(name=name[:160], description=description[:5000], price=price[:30],
                  category_id=category_id, is_active=is_active == "1")
    error = None
    if not 2 <= len(name) <= 160:
        error = "Название должно содержать от 2 до 160 символов."
    elif len(description) > 5000:
        error = "Описание не должно превышать 5000 символов."
    elif not price.isascii() or not price.isdigit() or len(price) > 9 or not 1 <= int(price) <= 100_000_000:
        error = "Цена должна быть целым числом от 1 до 100 000 000 тенге."
    elif not db.get(Category, category_id):
        error = "Выберите существующую категорию."
    if error:
        return product_form(request, db, product, values, error)
    if product is None:
        product = Product(slug="product-" + uuid4().hex)
        db.add(product)
    product.name, product.description = name, description
    product.price, product.category_id = int(price), category_id
    product.is_active = is_active == "1"
    db.commit()
    return redirect("/products")


@router.post("/products/new")
def create_product(request: Request, name: str = Form(""), description: str = Form(""),
                   price: str = Form(""), category_id: int = Form(0), is_active: str = Form("0"),
                   csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    return save_product(request, db, None, name, description, price, category_id, is_active)


@router.post("/products/{product_id}/edit")
def update_product(request: Request, product_id: int, name: str = Form(""), description: str = Form(""),
                   price: str = Form(""), category_id: int = Form(0), is_active: str = Form("0"),
                   csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(404, "Товар не найден.")
    return save_product(request, db, product, name, description, price, category_id, is_active)


@router.post("/products/{product_id}/visibility")
def visibility(request: Request, product_id: int, active: str = Form(""),
               csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    if active not in {"0", "1"}:
        raise HTTPException(400, "Недопустимое состояние.")
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(404, "Товар не найден.")
    product.is_active = active == "1"
    db.commit()
    return redirect("/products")


def categories_page(request, db, error=None):
    rows = db.execute(select(Category, func.count(Product.id)).outerjoin(Product)
                      .group_by(Category.id).order_by(Category.name)).all()
    return page(request, "admin_categories.html", "categories", 400 if error else 200, rows=rows, error=error)


@router.get("/categories")
def categories(request: Request, db: Session = Depends(admin_db)):
    return categories_page(request, db)


def category_form(request, category=None, name="", description="", error=None):
    return page(request, "admin_category_form.html", "categories", 400 if error else 200,
                category=category, name=name, description=description, error=error)


@router.get("/categories/new")
def new_category(request: Request, db: Session = Depends(admin_db)):
    return category_form(request)


@router.get("/categories/{category_id}/edit")
def edit_category(request: Request, category_id: int, db: Session = Depends(admin_db)):
    category = db.get(Category, category_id)
    if not category:
        raise HTTPException(404, "Категория не найдена.")
    return category_form(request, category, category.name, category.description or "")


def save_category(request, db, category, name, description):
    name, description = name.strip(), description.strip()
    error = None
    if not 2 <= len(name) <= 100:
        error = "Название должно содержать от 2 до 100 символов."
    elif len(description) > 500:
        error = "Описание не должно превышать 500 символов."
    elif any(c.name.casefold() == name.casefold() and (category is None or c.id != category.id)
             for c in db.scalars(select(Category))):
        error = "Категория с таким названием уже существует."
    if error:
        return category_form(request, category, name[:100], description[:500], error)
    if category is None:
        category = Category(slug="category-" + uuid4().hex)
        db.add(category)
    category.name, category.description = name, description
    db.commit()
    return redirect("/categories")


@router.post("/categories/new")
def create_category(request: Request, name: str = Form(""), description: str = Form(""),
                    csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    return save_category(request, db, None, name, description)


@router.post("/categories/{category_id}/edit")
def update_category(request: Request, category_id: int, name: str = Form(""),
                    description: str = Form(""), csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    category = db.get(Category, category_id)
    if not category:
        raise HTTPException(404, "Категория не найдена.")
    return save_category(request, db, category, name, description)


@router.post("/categories/{category_id}/delete")
def delete_category(request: Request, category_id: int, csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    category = db.get(Category, category_id)
    if not category:
        raise HTTPException(404, "Категория не найдена.")
    if db.scalar(select(func.count(Product.id)).where(Product.category_id == category_id)):
        return categories_page(request, db, "Нельзя удалить категорию с товарами. Сначала перенесите товары в другую категорию.")
    db.delete(category)
    db.commit()
    return redirect("/categories")


@router.get("/orders")
def orders(request: Request, status: str = "", q: str = "", db: Session = Depends(admin_db)):
    stmt = select(Order, User.email).join(User, Order.user_id == User.id).order_by(Order.created_at.desc(), Order.id.desc())
    if status in STATUS_LABELS:
        stmt = stmt.where(Order.status == status)
    records = db.execute(stmt).all()
    query = q.strip().casefold()
    if query:
        records = [(o, email) for o, email in records if query in email.casefold()
                   or query in o.customer_name.casefold() or query in str(o.id)]
    return page(request, "admin_orders.html", "orders", records=records, q=q, status=status)


@router.get("/orders/{order_id}")
def order_detail(request: Request, order_id: int, db: Session = Depends(admin_db)):
    order = db.scalar(select(Order).options(selectinload(Order.items)).where(Order.id == order_id))
    if not order:
        raise HTTPException(404, "Заказ не найден.")
    customer = db.get(User, order.user_id)
    return page(request, "admin_order.html", "orders", order=order, customer=customer)


@router.post("/orders/{order_id}/status")
def status_update(request: Request, order_id: int, status: str = Form(""),
                  csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    if status not in STATUS_LABELS:
        raise HTTPException(400, "Недопустимый статус.")
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "Заказ не найден.")
    order.status = status
    db.commit()
    return redirect(f"/orders/{order_id}")


@router.get("/users")
def users(request: Request, q: str = "", db: Session = Depends(admin_db)):
    # Only public profile fields and order counts are queried; no password hashes.
    rows = db.execute(select(User.id, User.name, User.email, User.role, func.count(Order.id))
                      .outerjoin(Order, Order.user_id == User.id).group_by(User.id).order_by(User.id)).all()
    query = q.strip().casefold()
    if query:
        rows = [row for row in rows if query in row.name.casefold() or query in row.email.casefold()]
    return page(request, "admin_users.html", "users", rows=rows, q=q)


@router.post("/products/{product_id}/photo")
def upload_photo(request: Request, product_id: int, photo: UploadFile = File(...),
                 csrf: str = Form(""), db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(404, "Товар не найден.")
    try:
        name = store_photo(photo.file)
    except ValueError as exc:
        return product_form(request, db, product, error=str(exc))
    finally:
        photo.file.close()
    old = product.image
    product.image = name
    try:
        db.commit()
    except Exception:
        (UPLOAD_DIR / name).unlink(missing_ok=True)
        raise
    # Remove only the file previously assigned to this product, not stock assets.
    if old and UPLOAD_RE.fullmatch(old):
        try:
            (UPLOAD_DIR / old).unlink(missing_ok=True)
        except OSError:
            pass
    return redirect(f"/products/{product_id}/edit")


@router.post("/products/{product_id}/photo/reset")
def reset_photo(request: Request, product_id: int, csrf: str = Form(""),
                db: Session = Depends(admin_db)):
    check_csrf(request, csrf)
    product = db.get(Product, product_id)
    if not product:
        raise HTTPException(404, "Товар не найден.")
    old = product.image
    product.image = None
    db.commit()
    if old and UPLOAD_RE.fullmatch(old):
        try:
            (UPLOAD_DIR / old).unlink(missing_ok=True)
        except OSError:
            pass
    return redirect(f"/products/{product_id}/edit")
