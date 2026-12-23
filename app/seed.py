from sqlalchemy import select
from app.database import SessionLocal
from app.models import Category, Product

CATEGORIES = [
("Посуда","posuda","Тарелки, чашки, кружки и сервизы."),
("Кастрюли и сковороды","cookware","Всё для приготовления любимых блюд."),
("Кухонные принадлежности","accessories","Практичные инструменты для кухни."),
("Хранение продуктов","storage","Контейнеры, банки и органайзеры."),
("Столовые приборы","cutlery","Приборы для повседневной сервировки."),
("Техника для кухни","appliances","Полезная техника для дома."),
("Формы для выпечки","bakeware","Формы и аксессуары для выпечки."),
]
PRODUCTS = [
("Набор керамических тарелок","ceramic-plates-set","Набор из четырёх керамических тарелок в минималистичном стиле.",12990,"posuda"),
("Чашка керамическая","ceramic-cup","Удобная чашка для чая и кофе с матовой поверхностью.",2490,"posuda"),
("Кружка с ручкой","everyday-mug","Универсальная кружка для горячих и холодных напитков.",1990,"posuda"),
("Кастрюля с крышкой 3 л","pot-3l","Практичная кастрюля для домашних блюд.",8990,"cookware"),
("Сковорода универсальная 26 см","frying-pan-26","Универсальная сковорода для жарки и тушения.",10990,"cookware"),
("Набор кухонных лопаток","kitchen-spatulas","Принадлежности для перемешивания и приготовления блюд.",3290,"accessories"),
("Разделочная доска","cutting-board","Доска для подготовки овощей, фруктов и других продуктов.",2790,"accessories"),
("Набор контейнеров для хранения","food-containers","Контейнеры для хранения продуктов и организации кухни.",4990,"storage"),
("Стеклянная банка с крышкой","glass-storage-jar","Банка для круп, специй и сыпучих продуктов.",1690,"storage"),
("Набор столовых приборов","cutlery-set","Набор приборов для домашней сервировки.",7990,"cutlery"),
("Электрический чайник","electric-kettle","Компактный электрический чайник для дома.",11990,"appliances"),
("Форма для выпечки","baking-pan","Форма для приготовления пирогов и запеканок.",3590,"bakeware"),
]

def seed_database():
    with SessionLocal() as db:
        # Populate only a fresh catalog. Administrative changes must survive restart.
        if db.scalar(select(Category.id).limit(1)) is not None or db.scalar(select(Product.id).limit(1)) is not None:
            return
        for name,slug,description in CATEGORIES:
            if not db.scalar(select(Category).where(Category.slug==slug)):
                db.add(Category(name=name,slug=slug,description=description))
        db.flush()
        ids={c.slug:c.id for c in db.scalars(select(Category)).all()}
        for name,slug,description,price,cat_slug in PRODUCTS:
            if not db.scalar(select(Product).where(Product.slug==slug)):
                db.add(Product(name=name,slug=slug,description=description,price=price,category_id=ids[cat_slug],image=None))
        db.commit()
