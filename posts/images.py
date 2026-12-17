import warnings
from io import BytesIO
from PIL import Image, UnidentifiedImageError
import os
import uuid
from pathlib import Path
import logging

logger = logging.getLogger(__name__)
PHOTOS_DIR = Path(os.environ.get("PHOTOS_DIR", "photos"))
MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000

PIL_FORMATS = {
    "jpeg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
}

IMAGE_FORMATS = {
    "jpeg": (".jpg", "image/jpeg"),
    "png": (".png", "image/png"),
    "webp": (".webp", "image/webp"),
}


def _detect_format(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return "webp"
    return None

def _validate_image(data, expected_format):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                if image.format != PIL_FORMATS[expected_format]:
                    raise ValueError("Le contenu ne correspond pas au format annoncé.")
                width, height = image.size
                if width <= 0 or height <= 0:
                    raise ValueError("Dimensions d'image invalides.")
                if width * height > MAX_IMAGE_PIXELS:
                    raise ValueError("Les dimensions de l'image sont trop importantes.")
                image.load()

    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning,) as exc:
        raise ValueError("Le fichier fourni n'est pas une image valide.") from exc

def save_image(file):
    if file is None or not file.filename:
        raise ValueError("Aucun fichier fourni.")
    data = file.stream.read(MAX_IMAGE_SIZE + 1)

    if not data:
        raise ValueError("L'image est vide.")
    if len(data) > MAX_IMAGE_SIZE:
        raise ValueError("L'image ne peut pas dépasser 5 Mio.")
    image_format = _detect_format(data)
    if image_format is None:
        raise ValueError("Format invalide. Formats acceptés : JPEG, PNG et WebP.")
    _validate_image(data, image_format)

    extension, _ = IMAGE_FORMATS[image_format]
    image_key = f"{uuid.uuid4().hex}{extension}"
    PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
    image_path = PHOTOS_DIR / image_key

    file_created = False
    try:
        with image_path.open("xb") as image_file:
            file_created = True
            image_file.write(data)

    except OSError:
        if file_created:
            try:
                image_path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Impossible de supprimer le fichier image incomplet.")
        raise
    return image_key


def get_image_path(image_key):
    if not isinstance(image_key, str):
        return None
    if not image_key or Path(image_key).name != image_key:
        return None
    
    image_path = PHOTOS_DIR / image_key
    if not image_path.is_file():
        return None
    return image_path


def get_image_mimetype(image_key):
    for extension, mimetype in ((".jpg", "image/jpeg"), (".png", "image/png"), (".webp", "image/webp"),):
        if image_key.endswith(extension):
            return mimetype
    return None


def delete_image(image_key):
    image_path = get_image_path(image_key)
    if image_path is not None:
        image_path.unlink(missing_ok=True)
