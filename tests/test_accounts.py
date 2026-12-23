"""Run: python -m unittest discover -s tests -v (uses a temporary database)."""
import os
import re
import tempfile
from io import BytesIO
from PIL import Image
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TEMP = tempfile.TemporaryDirectory()
os.environ["KH_UPLOAD_DIR"] = str(Path(TEMP.name) / "uploads")
os.environ["KH_DATABASE_URL"] = "sqlite:///" + (Path(TEMP.name) / "test.db").as_posix()
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.auth import SESSION_COOKIE, hash_password, verify_password, digest_token
from app.database import SessionLocal, engine
from app.models import User, UserSession, Product, CartItem, Order, OrderItem, Category
from app.manage import change_role
from app.seed import seed_database


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def csrf(self, path="/register"):
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        return re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)

    def register(self, email):
        return self.client.post("/register", data=dict(
            name="Тестовый покупатель", email=email, password="Strong-test-123",
            confirm="Strong-test-123", csrf=self.csrf(), role="admin"), follow_redirects=False)

    def test_catalog_and_guest(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertIn("Набор керамических тарелок", self.client.get("/catalog").text)
        self.assertEqual(self.client.get("/product/ceramic-cup").status_code, 200)
        self.assertEqual(self.client.get("/account", follow_redirects=False).headers["location"], "/login")
        self.assertEqual(self.client.get("/admin", follow_redirects=False).status_code, 303)

    def test_registration_and_password_hash(self):
        response = self.register("NEW@example.com")
        self.assertEqual(response.status_code, 303)
        self.assertIn("HttpOnly", response.headers["set-cookie"])
        self.assertIn("SameSite=lax", response.headers["set-cookie"])
        self.assertIn("Покупатель", self.client.get("/account").text)
        self.assertEqual(self.client.get("/admin").status_code, 403)
        raw = self.client.cookies.get(SESSION_COOKIE)
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.email == "new@example.com"))
            self.assertEqual(user.role, "customer")
            self.assertNotIn("Strong-test-123", user.password_hash)
            self.assertTrue(verify_password("Strong-test-123", user.password_hash))
            self.assertIsNotNone(db.get(UserSession, digest_token(raw)))
            self.assertIsNone(db.get(UserSession, raw))

    def test_password_salt(self):
        one, two = hash_password("same-password"), hash_password("same-password")
        self.assertNotEqual(one, two)
        self.assertTrue(verify_password("same-password", one))
        self.assertFalse(verify_password("wrong-password", two))

    def test_validation_duplicate_and_csrf(self):
        token = self.csrf()
        base = dict(name="Test", email="duplicate@example.com", password="Strong-test-123", confirm="Strong-test-123", csrf=token)
        self.assertEqual(self.client.post("/register", data={**base, "csrf": "wrong"}).status_code, 403)
        self.assertEqual(self.client.post("/register", data={**base, "confirm": "wrong"}).status_code, 400)
        self.assertEqual(self.client.post("/register", data={**base, "email": "bad"}).status_code, 400)
        self.assertEqual(self.client.post("/register", data={**base, "password": "short", "confirm": "short"}).status_code, 400)
        self.assertEqual(self.register("duplicate@example.com").status_code, 303)
        self.client.post("/logout", data={"csrf": token})
        self.assertEqual(self.client.post("/register", data={**base, "email": "DUPLICATE@example.com"}).status_code, 400)

    def test_login_logout_and_replay(self):
        self.register("login@example.com")
        token = self.csrf("/account")
        old = self.client.cookies.get(SESSION_COOKIE)
        self.assertEqual(self.client.post("/logout", data={"csrf": "wrong"}).status_code, 403)
        self.assertEqual(self.client.post("/logout", data={"csrf": token}, follow_redirects=False).status_code, 303)
        self.client.cookies.set(SESSION_COOKIE, old)
        self.assertEqual(self.client.get("/account", follow_redirects=False).status_code, 303)
        self.client.cookies.delete(SESSION_COOKIE)
        token = self.csrf("/login")
        data = dict(email="login@example.com", password="wrong", csrf=token)
        self.assertEqual(self.client.post("/login", data=data).status_code, 401)
        response = self.client.post("/login", data={**data, "password": "Strong-test-123"}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertNotEqual(old, self.client.cookies.get(SESSION_COOKIE))
        self.assertEqual(self.client.get("/account").status_code, 200)

    def test_admin_and_demotion(self):
        self.register("admin@example.com")
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertTrue(change_role("admin@example.com", "admin"))
        self.assertIn("Админ-панель", self.client.get("/admin").text)
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.assertTrue(change_role("admin@example.com", "customer"))
        self.assertEqual(self.client.get("/admin").status_code, 403)

    def test_expiry(self):
        self.register("expire@example.com")
        raw = self.client.cookies.get(SESSION_COOKIE)
        with SessionLocal() as db:
            session = db.get(UserSession, digest_token(raw))
            session.expires_at = int(time.time()) - 1
            db.commit()
        self.assertEqual(self.client.get("/account", follow_redirects=False).status_code, 303)


    def product_id(self, slug="ceramic-cup"):
        with SessionLocal() as db:
            return db.scalar(select(Product.id).where(Product.slug == slug))

    def add_item(self, product_id, quantity=1):
        return self.client.post(f"/cart/add/{product_id}", data={
            "csrf": self.csrf("/account"), "quantity": quantity}, follow_redirects=False)

    def cart_id(self, email):
        with SessionLocal() as db:
            return db.scalar(select(CartItem.id).join(User, CartItem.user_id == User.id)
                             .where(User.email == email))

    def order_data(self, method="pickup", **extra):
        return dict(name="Test User", phone="+7 700 123 45 67", address="Кокшетау, дом 1",
                    delivery_method=method, csrf=self.csrf("/checkout"), **extra)

    def test_shop_guest(self):
        self.assertIn("Войдите", self.client.get("/cart").text)
        self.assertEqual(self.client.get("/checkout", follow_redirects=False).status_code, 303)
        self.assertEqual(self.client.get("/orders", follow_redirects=False).status_code, 303)
        token = self.csrf()
        r = self.client.post(f"/cart/add/{self.product_id()}", data={"csrf": token},
                             follow_redirects=False)
        self.assertEqual(r.headers["location"], "/login")

    def test_shop_cart_crud(self):
        self.register("cart@example.com")
        pid = self.product_id()
        self.assertIn("В корзину", self.client.get("/catalog").text)
        self.assertIn("В корзину", self.client.get("/product/ceramic-cup").text)
        self.assertEqual(self.add_item(pid, 2).status_code, 303)
        self.assertEqual(self.add_item(pid, 3).status_code, 303)
        item_id = self.cart_id("cart@example.com")
        with SessionLocal() as db:
            self.assertEqual(db.get(CartItem, item_id).quantity, 5)
        token = self.csrf("/cart")
        self.assertEqual(self.client.post(f"/cart/update/{item_id}", data={"csrf": token, "quantity": 0}).status_code, 400)
        self.assertEqual(self.client.post(f"/cart/update/{item_id}", data={"csrf": token, "quantity": 100}).status_code, 400)
        self.assertEqual(self.client.post(f"/cart/update/{item_id}", data={"csrf": "bad", "quantity": 2}).status_code, 403)
        self.assertEqual(self.client.post(f"/cart/update/{item_id}", data={"csrf": token, "quantity": 2}, follow_redirects=False).status_code, 303)
        with SessionLocal() as db:
            self.assertEqual(db.get(CartItem, item_id).quantity, 2)
        self.client.post("/logout", data={"csrf": token})
        self.client.post("/login", data={"csrf": self.csrf("/login"), "email": "cart@example.com", "password": "Strong-test-123"})
        self.assertIn("Чашка керамическая", self.client.get("/cart").text)
        self.assertEqual(self.client.post(f"/cart/remove/{item_id}", data={"csrf": self.csrf("/cart")}, follow_redirects=False).status_code, 303)
        self.assertIn("Корзина пока пуста", self.client.get("/cart").text)

    def test_shop_checkout_and_snapshot(self):
        self.register("order@example.com")
        pid = self.product_id()
        self.add_item(pid, 2)
        with SessionLocal() as db:
            price = db.get(Product, pid).price
        data = self.order_data("courier", total=1, price=1, delivery_fee=0, status="completed")
        self.assertEqual(self.client.post("/checkout", data={**data, "address": ""}).status_code, 400)
        self.assertEqual(self.client.post("/checkout", data={**data, "phone": "abc"}).status_code, 400)
        self.assertEqual(self.client.post("/checkout", data={**data, "delivery_method": "free"}).status_code, 400)
        self.assertEqual(self.client.post("/checkout", data={**data, "csrf": "bad"}).status_code, 403)
        response = self.client.post("/checkout", data=data, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        order_id = int(response.headers["location"].split("/")[-1])
        with SessionLocal() as db:
            order = db.get(Order, order_id)
            self.assertEqual(order.subtotal, price * 2)
            self.assertEqual(order.total, price * 2 + 1500)
            self.assertEqual(order.status, "new")
            self.assertEqual(order.items[0].unit_price, price)
            self.assertEqual(order.items[0].quantity, 2)
            self.assertEqual(order.payment_method, "on_receipt")
            db.get(Product, pid).price = price + 100
            db.commit()
        self.assertIn(f"Заказ №{order_id}", self.client.get(f"/orders/{order_id}").text)
        with SessionLocal() as db:
            self.assertEqual(db.get(Order, order_id).items[0].unit_price, price)
            db.get(Product, pid).price = price
            db.commit()
        self.assertIsNone(self.cart_id("order@example.com"))
        self.assertIn(f"Заказ №{order_id}", self.client.get("/account").text)
        self.assertIn(f"Заказ №{order_id}", self.client.get("/orders").text)
        self.assertEqual(self.client.post("/checkout", data=data, follow_redirects=False).headers["location"], "/cart")

    def test_shop_pickup_and_isolation(self):
        self.register("owner@example.com")
        self.add_item(self.product_id("pot-3l"))
        item_id = self.cart_id("owner@example.com")
        response = self.client.post("/checkout", data=self.order_data(), follow_redirects=False)
        order_id = int(response.headers["location"].split("/")[-1])
        with SessionLocal() as db:
            order = db.get(Order, order_id)
            self.assertEqual(order.delivery_fee, 0)
            self.assertEqual(order.total, order.subtotal)
            self.assertEqual(order.address, "")
        self.add_item(self.product_id())
        item_id = self.cart_id("owner@example.com")
        self.client.post("/logout", data={"csrf": self.csrf("/account")})
        self.register("stranger@example.com")
        token = self.csrf("/account")
        self.assertEqual(self.client.get(f"/orders/{order_id}").status_code, 404)
        self.assertEqual(self.client.post(f"/cart/update/{item_id}", data={"csrf": token, "quantity": 3}).status_code, 404)
        self.assertEqual(self.client.post(f"/cart/remove/{item_id}", data={"csrf": token}).status_code, 404)
        self.assertIn("Корзина пока пуста", self.client.get("/cart").text)

    def test_shop_unavailable(self):
        self.register("unavailable@example.com")
        pid = self.product_id()
        self.assertEqual(self.add_item(pid, 99).status_code, 303)
        self.assertEqual(self.add_item(pid).status_code, 400)
        with SessionLocal() as db:
            db.get(Product, pid).is_active = False
            db.commit()
        try:
            self.assertIn("Товар недоступен", self.client.get("/cart").text)
            self.assertEqual(self.client.get("/checkout", follow_redirects=False).headers["location"], "/cart")
            self.assertEqual(self.add_item(pid).status_code, 404)
        finally:
            with SessionLocal() as db:
                db.get(Product, pid).is_active = True
                db.commit()


    def become_admin(self, email):
        self.register(email)
        self.assertTrue(change_role(email, "admin"))
        return self.csrf("/admin")

    def test_management_permissions(self):
        self.assertEqual(self.client.get("/admin/products", follow_redirects=False).status_code, 303)
        self.register("not-admin@example.com")
        token = self.csrf("/account")
        for path in ["/admin", "/admin/products", "/admin/categories", "/admin/orders", "/admin/users",
                     "/admin/products/new", "/admin/categories/new", "/admin/products/1/edit", "/admin/orders/1"]:
            self.assertEqual(self.client.get(path, follow_redirects=False).status_code, 403, path)
        for path in ["/admin/products/new", "/admin/products/1/edit", "/admin/products/1/visibility",
                     "/admin/categories/new", "/admin/categories/1/edit", "/admin/categories/1/delete",
                     "/admin/orders/1/status"]:
            self.assertEqual(self.client.post(path, data={"csrf": token}, follow_redirects=False).status_code, 403, path)

    def test_management_products(self):
        token = self.become_admin("manager-products@example.com")
        with SessionLocal() as db:
            category_id = db.scalar(select(Category.id).where(Category.slug == "posuda"))
        data = dict(name="Тестовая миска", description="Керамика", price="3450",
                    category_id=category_id, is_active="1", csrf=token)
        self.assertEqual(self.client.get("/admin/products/new").status_code, 200)
        self.assertEqual(self.client.post("/admin/products/new", data={**data, "csrf": "bad"}).status_code, 403)
        self.assertEqual(self.client.post("/admin/products/new", data={**data, "price": "-1"}).status_code, 400)
        self.assertEqual(self.client.post("/admin/products/new", data={**data, "category_id": 99999}).status_code, 400)
        self.assertEqual(self.client.post("/admin/products/new", data=data, follow_redirects=False).status_code, 303)
        with SessionLocal() as db:
            product = db.scalar(select(Product).where(Product.name == data["name"]))
            pid, slug = product.id, product.slug
        self.assertIn("Тестовая миска", self.client.get("/catalog").text)
        self.assertIn("Тестовая миска", self.client.get("/admin/products?q=МИСКА").text)
        self.assertEqual(self.client.get(f"/admin/products/{pid}/edit").status_code, 200)
        self.assertEqual(self.client.post(f"/admin/products/{pid}/edit",
            data={**data, "name": "Миска обновлённая", "price": "4200"}, follow_redirects=False).status_code, 303)
        self.assertIn("4 200", self.client.get(f"/product/{slug}").text)
        self.assertEqual(self.client.post(f"/admin/products/{pid}/visibility",
            data={"csrf": token, "active": "0"}, follow_redirects=False).status_code, 303)
        self.assertEqual(self.client.get(f"/product/{slug}").status_code, 404)
        self.assertNotIn("Миска обновлённая", self.client.get("/catalog").text)
        seed_database()
        with SessionLocal() as db:
            p = db.get(Product, pid)
            self.assertFalse(p.is_active)
            self.assertEqual(p.price, 4200)
        self.assertEqual(self.client.post(f"/admin/products/{pid}/visibility",
            data={"csrf": token, "active": "1"}, follow_redirects=False).status_code, 303)
        self.assertEqual(self.client.get(f"/product/{slug}").status_code, 200)

    def test_management_categories(self):
        token = self.become_admin("manager-categories@example.com")
        data = dict(name="Тестовая категория", description="Описание", csrf=token)
        self.assertEqual(self.client.get("/admin/categories/new").status_code, 200)
        self.assertEqual(self.client.post("/admin/categories/new", data=data, follow_redirects=False).status_code, 303)
        self.assertEqual(self.client.post("/admin/categories/new", data={**data, "name": "ТЕСТОВАЯ КАТЕГОРИЯ"}).status_code, 400)
        with SessionLocal() as db:
            category = db.scalar(select(Category).where(Category.name == data["name"]))
            cid = category.id
            busy = db.scalar(select(Category.id).where(Category.slug == "posuda"))
        self.assertEqual(self.client.get(f"/admin/categories/{cid}/edit").status_code, 200)
        self.assertEqual(self.client.post(f"/admin/categories/{cid}/edit",
            data={**data, "name": "Новая категория"}, follow_redirects=False).status_code, 303)
        self.assertIn("Новая категория", self.client.get("/catalog").text)
        self.assertEqual(self.client.post(f"/admin/categories/{busy}/delete", data={"csrf": token}).status_code, 400)
        self.assertEqual(self.client.post(f"/admin/categories/{cid}/delete",
            data={"csrf": token}, follow_redirects=False).status_code, 303)
        seed_database()
        with SessionLocal() as db:
            self.assertIsNone(db.get(Category, cid))

    def test_management_orders_and_users(self):
        self.register("customer-managed@example.com")
        self.add_item(self.product_id())
        order_resp = self.client.post("/checkout", data=self.order_data("pickup"), follow_redirects=False)
        oid = int(order_resp.headers["location"].split("/")[-1])
        self.client.post("/logout", data={"csrf": self.csrf("/account")})
        token = self.become_admin("manager-orders@example.com")
        self.assertIn("customer-managed@example.com", self.client.get("/admin/orders?q=customer-managed").text)
        self.assertIn("customer-managed@example.com", self.client.get(f"/admin/orders/{oid}").text)
        users = self.client.get("/admin/users?q=customer-managed")
        self.assertEqual(users.status_code, 200)
        self.assertIn("customer-managed@example.com", users.text)
        self.assertNotIn("pbkdf2_sha256", users.text)
        self.assertEqual(self.client.post(f"/admin/orders/{oid}/status", data={"csrf": token, "status": "unknown"}).status_code, 400)
        self.assertEqual(self.client.post(f"/admin/orders/{oid}/status", data={"csrf": "bad", "status": "completed"}).status_code, 403)
        self.assertEqual(self.client.post(f"/admin/orders/{oid}/status", data={"csrf": token, "status": "completed"}, follow_redirects=False).status_code, 303)
        self.assertIn(f"№{oid}", self.client.get("/admin/orders?status=completed").text)
        self.client.post("/logout", data={"csrf": self.csrf("/account")})
        self.client.post("/login", data={"csrf": self.csrf("/login"), "email": "customer-managed@example.com", "password": "Strong-test-123"})
        self.assertIn("Выполнен", self.client.get(f"/orders/{oid}").text)
        self.assertIn("Выполнен", self.client.get("/account").text)
        self.assertEqual(self.client.get(f"/admin/orders/{oid}").status_code, 403)


    def test_visual_default_images_and_search(self):
        page = self.client.get("/")
        self.assertIn("/static/images/hero.webp", page.text)
        self.assertEqual(self.client.get("/static/images/hero.webp").status_code, 200)
        catalog = self.client.get("/catalog")
        for slug in ("ceramic-plates-set", "ceramic-cup", "everyday-mug", "pot-3l", "frying-pan-26",
                     "kitchen-spatulas", "cutting-board", "food-containers", "glass-storage-jar",
                     "cutlery-set", "electric-kettle", "baking-pan"):
            url = f"/static/images/products/{slug}.webp"
            self.assertIn(url, catalog.text)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            with Image.open(BytesIO(response.content)) as picture:
                self.assertEqual(picture.format, "WEBP")
        page = self.client.get("/catalog?q=ЧАШКА")
        self.assertIn("Чашка керамическая", page.text)
        self.assertNotIn("Электрический чайник", page.text)
        page = self.client.get("/catalog?min_price=2000&max_price=3000")
        self.assertIn("Чашка керамическая", page.text)
        self.assertNotIn("Электрический чайник", page.text)
        self.assertIn("Укажите корректный диапазон", self.client.get("/catalog?min_price=5000&max_price=100").text)
        asc = self.client.get("/catalog?sort=price_asc").text
        desc = self.client.get("/catalog?sort=price_desc").text
        self.assertLess(asc.index("Стеклянная банка с крышкой"), asc.index("Набор керамических тарелок"))
        self.assertLess(desc.index("Набор керамических тарелок"), desc.index("Стеклянная банка с крышкой"))

    def test_visual_upload_replace_and_reset(self):
        token = self.become_admin("photo-admin@example.com")
        pid = self.product_id("ceramic-cup")
        url = f"/admin/products/{pid}/photo"
        buf = BytesIO()
        Image.new("RGB", (50, 40), "#c7a384").save(buf, "PNG")
        data = buf.getvalue()
        def upload(blob, csrf=token, filename="../../bad.png"):
            return self.client.post(url, data={"csrf": csrf},
                                    files={"photo": (filename, blob, "image/png")}, follow_redirects=False)
        self.assertEqual(upload(data, csrf="bad").status_code, 403)
        self.assertEqual(upload(b"<script>alert(1)</script>").status_code, 400)
        self.assertEqual(upload(b"X" * (5 * 1024 * 1024 + 1)).status_code, 400)
        self.assertEqual(upload(data).status_code, 303)
        with SessionLocal() as db:
            filename = db.get(Product, pid).image
            self.assertRegex(filename, r"^[a-f0-9]{32}\.webp$")
        self.assertIn("/uploads/" + filename, self.client.get("/product/ceramic-cup").text)
        response = self.client.get("/uploads/" + filename)
        self.assertEqual(response.status_code, 200)
        with Image.open(BytesIO(response.content)) as picture:
            self.assertEqual(picture.format, "WEBP")
        self.assertEqual(upload(data).status_code, 303)
        self.assertEqual(self.client.get("/uploads/" + filename).status_code, 404)
        self.assertEqual(self.client.post(url + "/reset", data={"csrf": token}, follow_redirects=False).status_code, 303)
        self.assertIn("/static/images/products/ceramic-cup.webp", self.client.get("/product/ceramic-cup").text)

    def test_visual_upload_permissions(self):
        self.register("photo-customer@example.com")
        token = self.csrf("/account")
        pid = self.product_id()
        buf = BytesIO()
        Image.new("RGB", (20, 20)).save(buf, "PNG")
        self.assertEqual(self.client.post(f"/admin/products/{pid}/photo", data={"csrf": token},
                         files={"photo": ("sample.png", buf.getvalue(), "image/png")}).status_code, 403)
        self.assertEqual(self.client.post(f"/admin/products/{pid}/photo/reset", data={"csrf": token}).status_code, 403)


    def test_final_information_and_errors(self):
        response = self.client.get("/about")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Фактические продажи не производятся", response.text)
        self.assertEqual(self.client.get("/openapi.json").json()["info"]["version"], "1.0.0")
        not_found = self.client.get("/product/does-not-exist", headers={"accept": "text/html"})
        self.assertEqual(not_found.status_code, 404)
        self.assertIn("Страница не найдена", not_found.text)
        self.assertEqual(not_found.headers.get("cache-control"), "no-store")
        self.register("final-error@example.com")
        forbidden = self.client.get("/admin", headers={"accept": "text/html"})
        self.assertEqual(forbidden.status_code, 403)
        self.assertIn("Доступ запрещён", forbidden.text)
        token = self.csrf("/account")
        invalid = self.client.post(f"/cart/add/{self.product_id()}",
            data={"csrf": token, "quantity": "invalid"}, headers={"accept":"text/html"})
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("Проверьте данные", invalid.text)

    def test_final_concurrent_checkout(self):
        self.register("double-checkout@example.com")
        self.add_item(self.product_id())
        data = self.order_data()
        cookies = dict(self.client.cookies)
        def submit():
            # Separate clients use the same account/session, as two browser tabs could.
            other = TestClient(app, cookies=cookies)
            try:
                return other.post("/checkout", data=data, follow_redirects=False)
            finally:
                other.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: submit(), range(2)))
        self.assertTrue(all(r.status_code == 303 for r in responses))
        paths = [r.headers["location"] for r in responses]
        self.assertEqual(sum(path.startswith("/orders/") for path in paths), 1)
        self.assertIn("/cart", paths)
        with SessionLocal() as db:
            orders = db.scalars(select(Order).join(User, Order.user_id == User.id)
                                .where(User.email == "double-checkout@example.com")).all()
            self.assertEqual(len(orders), 1)

    @classmethod
    def tearDownClass(cls):
        engine.dispose()
        TEMP.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
