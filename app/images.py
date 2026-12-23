"""Local catalogue images and sanitised administrator uploads."""
from io import BytesIO
from pathlib import Path
import os
import re
import uuid
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

STATIC = Path(__file__).resolve().parent / "static"
STATIC_IMAGES = STATIC / "images"
UPLOAD_DIR = Path(os.getenv("KH_UPLOAD_DIR", str(STATIC_IMAGES / "uploads")))
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
UPLOAD_RE = re.compile(r"[0-9a-f]{32}\.webp")
DEFAULT_SLUGS = {
    "ceramic-plates-set", "ceramic-cup", "everyday-mug", "pot-3l", "frying-pan-26",
    "kitchen-spatulas", "cutting-board", "food-containers", "glass-storage-jar",
    "cutlery-set", "electric-kettle", "baking-pan",
}


def product_photo(product):
    """Return a local URL path, never arbitrary user-controlled URLs."""
    if product is not None:
        if product.image and UPLOAD_RE.fullmatch(product.image) and (UPLOAD_DIR / product.image).is_file():
            return "/uploads/" + product.image
        if product.slug in DEFAULT_SLUGS and (STATIC_IMAGES / "products" / (product.slug + ".webp")).is_file():
            return "/static/images/products/" + product.slug + ".webp"
    return None


def store_photo(file):
    """Decode and re-encode still JPEG, PNG or WebP, with size and pixel caps."""
    raw = file.read(MAX_UPLOAD_BYTES + 1)
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError("Размер фотографии должен быть не более 5 МБ.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as original:
                if original.format not in {"JPEG", "PNG", "WEBP"} or getattr(original, "n_frames", 1) != 1:
                    raise ValueError("Выберите обычное изображение JPG, PNG или WebP.")
                if original.width * original.height > MAX_PIXELS:
                    raise ValueError("Изображение слишком большое. Максимум 16 мегапикселей.")
                image = ImageOps.exif_transpose(original)
                image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
                if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    background = Image.new("RGB", rgba.size, "#f7f4ee")
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    image = background
                else:
                    image = image.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError) as exc:
        raise ValueError("Не удалось прочитать изображение. Проверьте формат и размер.") from exc
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex + ".webp"
    path = UPLOAD_DIR / name
    temporary = UPLOAD_DIR / (name + ".tmp")
    try:
        image.save(temporary, "WEBP", quality=88, method=4)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return name
