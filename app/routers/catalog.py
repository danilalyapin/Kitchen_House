from fastapi import APIRouter, Depends, HTTPException, Request, Query
from app.views import templates
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from app.database import SessionLocal
from app.models import Category, Product

router = APIRouter()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/catalog")
def catalog(request: Request, q: str = "", category: str = "", min_price: str = "",
            max_price: str = "", sort: str = "default", db: Session = Depends(get_db)):
    categories = db.scalars(select(Category).order_by(Category.name)).all()
    stmt = select(Product).options(joinedload(Product.category)).where(Product.is_active.is_(True))
    if category:
        stmt = stmt.join(Product.category).where(Category.slug == category)
    error = ""
    lower, upper = None, None
    try:
        if min_price:
            lower = int(min_price)
        if max_price:
            upper = int(max_price)
        if any(n is not None and not 0 <= n <= 100_000_000 for n in (lower, upper)):
            raise ValueError()
        if lower is not None and upper is not None and lower > upper:
            raise ValueError()
    except ValueError:
        error = "Укажите корректный диапазон цен."
        lower = upper = None
    if lower is not None:
        stmt = stmt.where(Product.price >= lower)
    if upper is not None:
        stmt = stmt.where(Product.price <= upper)
    if sort == "price_asc":
        stmt = stmt.order_by(Product.price, Product.id)
    elif sort == "price_desc":
        stmt = stmt.order_by(Product.price.desc(), Product.id)
    elif sort == "newest":
        stmt = stmt.order_by(Product.id.desc())
    else:
        sort = "default"
        stmt = stmt.order_by(Product.id)
    products = db.scalars(stmt).all()
    term = q.strip().casefold()
    if term:
        products = [p for p in products if term in p.name.casefold() or term in (p.description or "").casefold()]
    return templates.TemplateResponse(request=request, name="catalog.html", context={
        "products": products, "categories": categories, "selected_category": category,
        "search_query": q, "min_price": min_price, "max_price": max_price, "sort": sort, "error": error})


@router.get("/product/{slug}")
def product_detail(request: Request, slug: str, db: Session = Depends(get_db)):
    product = db.scalar(select(Product).options(joinedload(Product.category))
                        .where(Product.slug == slug, Product.is_active.is_(True)))
    if product is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    return templates.TemplateResponse(request=request, name="product.html", context={"product": product})
