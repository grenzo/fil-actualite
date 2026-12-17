"""Validation et stockage des photos : dossier local en développement, S3 sur AWS."""

import uuid
import warnings
from io import BytesIO
from pathlib import Path

import boto3
from PIL import Image, UnidentifiedImageError

MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
FORMATS = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
}
MIMETYPES = dict(FORMATS.values())


class InvalidImage(ValueError):
    """Le fichier reçu n'est pas une photo acceptée."""


def signature(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def validate(data):
    """Renvoie l'extension et le type MIME, ou lève InvalidImage."""
    if not data:
        raise InvalidImage("La photo est vide.")
    if len(data) > MAX_IMAGE_SIZE:
        raise InvalidImage("La photo ne peut pas dépasser 5 Mo.")
    expected = signature(data)
    if expected is None:
        raise InvalidImage("Formats acceptés : JPEG, PNG et WebP.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                width, height = image.size
                if image.format != expected:
                    raise InvalidImage(
                        "Le contenu ne correspond pas au format annoncé."
                    )
                if width * height > MAX_IMAGE_PIXELS:
                    raise InvalidImage("Les dimensions de la photo sont trop grandes.")
                image.load()
    except InvalidImage:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise InvalidImage("Le fichier n'est pas une image valide.") from error
    return FORMATS[expected]


def new_key(extension):
    return uuid.uuid4().hex + extension


def mimetype(key):
    return MIMETYPES.get(Path(key).suffix)


class LocalImages:
    """Photos dans un dossier, monté en volume par Docker Compose."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def init(self):
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, key):
        if not isinstance(key, str) or not key or Path(key).name != key:
            return None
        return self.directory / key

    def save(self, data, extension):
        key = new_key(extension)
        path = self.directory / key
        try:
            with path.open("xb") as output:
                output.write(data)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return key

    def read(self, key):
        path = self._path(key)
        if path is None or not path.is_file():
            return None
        return path.read_bytes()

    def delete(self, key):
        path = self._path(key)
        if path is not None:
            path.unlink(missing_ok=True)


class S3Images:
    """Photos dans un bucket S3 privé, sous le préfixe photos/."""

    PREFIX = "photos/"

    def __init__(self, bucket, client=None):
        self.bucket = bucket
        self.client = client or boto3.client("s3")

    def init(self):
        pass

    def save(self, data, extension):
        key = new_key(extension)
        self.client.put_object(
            Bucket=self.bucket,
            Key=self.PREFIX + key,
            Body=data,
            ContentType=MIMETYPES[extension],
        )
        return key

    def read(self, key):
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self.PREFIX + key)
        except self.client.exceptions.NoSuchKey:
            return None
        return response["Body"].read()

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=self.PREFIX + key)


def from_config(config):
    if config.get("PHOTOS_BUCKET"):
        return S3Images(config["PHOTOS_BUCKET"])
    return LocalImages(config["PHOTOS_DIR"])
