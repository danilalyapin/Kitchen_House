from contextlib import asynccontextmanager
from pathlib import Path
import secrets

from fastapi import FastAPI, Request, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth import CSRF_COOKIE, SECURE_COOKIE, SESSION_TTL
from app.database import init_db
from app.seed import seed_database
from app.routers.catalog import router as catalog_router, get_db
from app.routers.accounts import router as accounts_router
from app.views import templates
from app.images import UPLOAD_DIR
from app.models import Category, Product
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from app.routers.shop import router as shop_router
from app.routers.admin import router as admin_router

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_database()
    yield


app = FastAPI(title="Kitchen House", description="Интернет-магазин посуды и товаров для кухни",
              version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.middleware("http")
async def protect_forms(request: Request, call_next):
    token = request.cookies.get(CSRF_COOKIE, "")
    fresh = len(token) != 43 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in token)
    request.state.csrf = secrets.token_urlsafe(32) if fresh else token
    response = await call_next(request)
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if fresh:
            response.set_cookie(CSRF_COOKIE, request.state.csrf, max_age=SESSION_TTL,
                                httponly=True, secure=SECURE_COOKIE, samesite="strict", path="/")
    return response


app.include_router(catalog_router)
app.include_router(accounts_router)
app.include_router(shop_router)
app.include_router(admin_router)


@app.get("/")
def home(request: Request, db: Session = Depends(get_db)):
    products = db.scalars(select(Product).options(joinedload(Product.category))
                          .where(Product.is_active.is_(True)).order_by(Product.id)).all()
    featured = products[:4]
    categories = {}
    for product in products:
        if product.category_id not in categories:
            categories[product.category_id] = product
    return templates.TemplateResponse(request=request, name="index.html", context={
        "store_name": "Kitchen House", "featured": featured, "category_products": list(categories.values())})


@app.get("/health")
def health():
    return {"status": "ok", "project": "Kitchen House"}


@app.get("/about")
def about(request: Request):
    return templates.TemplateResponse(request=request, name="about.html", context={})


@app.exception_handler(StarletteHTTPException)
async def browser_http_error(request: Request, exc: StarletteHTTPException):
    if "text/html" not in request.headers.get("accept", "") or exc.status_code not in {400, 403, 404}:
        return await http_exception_handler(request, exc)
    titles = {400: "Некорректный запрос", 403: "Доступ запрещён", 404: "Страница не найдена"}
    messages = {400: "Проверьте введённые данные.", 403: "У вас нет доступа к этому действию.",
                404: "Запрошенная страница или товар недоступны."}
    return templates.TemplateResponse(request=request, name="error.html", status_code=exc.status_code,
                                      context={"code": exc.status_code, "heading": titles[exc.status_code],
                                               "message": messages[exc.status_code]})


@app.exception_handler(RequestValidationError)
async def browser_validation_error(request: Request, exc: RequestValidationError):
    if "text/html" not in request.headers.get("accept", ""):
        return await request_validation_exception_handler(request, exc)
    return templates.TemplateResponse(request=request, name="error.html", status_code=422,
                                      context={"code": 422, "heading": "Проверьте данные",
                                               "message": "Некоторые поля заполнены неверно."})
