"""Appels HTTP aux services métier, avec authentification et délais bornés."""

from contextlib import contextmanager
from urllib.parse import urlsplit

import requests

IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024
LABELS = {
    "users": "des comptes",
    "posts": "des publications",
    "feed": "du fil d'actualité",
}


class ServiceError(Exception):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.message = message
        self.status = status


class Services:
    def __init__(self, urls, timeout=5):
        self.urls = {}
        for name, url in urls.items():
            parsed = urlsplit(url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.query
                or parsed.fragment
                or parsed.username
            ):
                raise RuntimeError(f"Adresse du service {name} invalide.")
            self.urls[name] = url.rstrip("/")
        self.timeout = float(timeout)
        if not 0 < self.timeout <= 30:
            raise RuntimeError(
                "SERVICE_TIMEOUT doit être compris entre 0 et 30 secondes."
            )

    @contextmanager
    def open(self, service, method, path, token=None, **kwargs):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.request(
                    method,
                    self.urls[service] + path,
                    headers=headers,
                    timeout=(2, self.timeout),
                    allow_redirects=False,
                    **kwargs,
                ) as response:
                    if not 200 <= response.status_code < 300:
                        if (
                            response.status_code >= 500
                            or 300 <= response.status_code < 400
                        ):
                            raise ServiceError(
                                f"Le service {LABELS[service]} est temporairement indisponible."
                            )
                        try:
                            message = response.json().get("error")
                        except (ValueError, AttributeError):
                            message = None
                        if not isinstance(message, str):
                            raise ServiceError(
                                f"Le service {LABELS[service]} est temporairement indisponible."
                            )
                        raise ServiceError(message, response.status_code)
                    yield response
        except requests.RequestException as error:
            raise ServiceError(
                f"Le service {LABELS[service]} ne répond pas. Réessaie dans un instant."
            ) from error

    def json(self, service, method, path, token=None, **kwargs):
        with self.open(service, method, path, token, **kwargs) as response:
            if response.status_code == 204:
                return None
            try:
                data = response.json()
            except ValueError as error:
                raise ServiceError(
                    "La réponse reçue est illisible. Réessaie dans un instant."
                ) from error
            if not isinstance(data, dict):
                raise ServiceError(
                    "La réponse reçue est incomplète. Réessaie dans un instant."
                )
            return data

    def image(self, post_id, token):
        with self.open(
            "posts", "GET", f"/posts/{post_id}/image", token, stream=True
        ) as response:
            mimetype = (
                response.headers.get("Content-Type", "")
                .split(";", 1)[0]
                .strip()
                .lower()
            )
            if mimetype not in IMAGE_TYPES:
                raise ServiceError("Le format de cette photo n'est pas pris en charge.")
            data = bytearray()
            for chunk in response.iter_content(64 * 1024):
                data.extend(chunk)
                if len(data) > MAX_IMAGE_SIZE:
                    raise ServiceError("Cette photo dépasse la taille autorisée.")
            if not data:
                raise ServiceError("Cette photo est vide.")
            return bytes(data), mimetype


def collection(data, key):
    value = data.get(key)
    if not isinstance(value, list):
        raise ServiceError("La réponse reçue est incomplète. Réessaie dans un instant.")
    return value


def identifier(value):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and 1 <= value <= 2**63 - 1
    )
