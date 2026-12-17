"""API des publications et de leurs photos."""

import os
from pathlib import Path

from flask import Flask, Response, current_app, g, jsonify, request
from werkzeug.exceptions import HTTPException

from . import images, storage
from .auth import get_jwt_secret, require_auth

MAX_CONTENT = 5000
DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_AUTHORS = 100
MAX_ID = 2**63 - 1


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        JWT_SECRET=os.environ.get("JWT_SECRET"),
        DB_PATH=os.environ.get("DB_PATH", str(Path(app.instance_path) / "posts.db")),
        PHOTOS_DIR=os.environ.get(
            "PHOTOS_DIR", str(Path(app.instance_path) / "photos")
        ),
        POSTS_TABLE=os.environ.get("POSTS_TABLE"),
        PHOTOS_BUCKET=os.environ.get("PHOTOS_BUCKET"),
        MAX_CONTENT_LENGTH=images.MAX_IMAGE_SIZE + 64 * 1024,
    )
    app.config.update(config or {})
    with app.app_context():
        get_jwt_secret()
    store = app.config.get("POSTS_STORAGE") or storage.from_config(app.config)
    photos = app.config.get("PHOTOS_STORAGE") or images.from_config(app.config)
    store.init_db()
    photos.init()

    @app.errorhandler(HTTPException)
    def http_error(error):
        if error.code == 413:
            return jsonify(error="La photo ne peut pas dépasser 5 Mo."), 413
        return jsonify(error=error.description), error.code

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.post("/posts")
    @require_auth
    def create_post():
        content = request.form.get("content", "").strip()
        if not 1 <= len(content) <= MAX_CONTENT:
            return jsonify(error="Le texte doit contenir de 1 à 5 000 caractères."), 400
        photo = request.files.get("photo")
        image_key = None
        if photo and photo.filename:
            data = photo.stream.read(images.MAX_IMAGE_SIZE + 1)
            try:
                extension, _ = images.validate(data)
            except images.InvalidImage as error:
                return jsonify(error=str(error)), 400
            image_key = photos.save(data, extension)
        try:
            post = store.create(g.user_id, content, image_key)
        except Exception:
            if image_key:
                photos.delete(image_key)
            raise
        response = jsonify(post=public_post(post))
        response.headers["Location"] = f"/posts/{post['id']}"
        return response, 201

    @app.get("/posts")
    @require_auth
    def list_posts():
        authors = id_list(request.args.get("authors", ""))
        if authors is None:
            return jsonify(
                error="authors doit contenir de 1 à 100 identifiants positifs séparés par des virgules."
            ), 400
        limit = request.args.get("limit", str(DEFAULT_LIMIT))
        if not (limit.isascii() and limit.isdecimal() and 1 <= int(limit) <= MAX_LIMIT):
            return jsonify(error="limit doit être un entier entre 1 et 100."), 400
        posts = store.by_authors(authors, int(limit))
        return jsonify(posts=[public_post(post) for post in posts])

    @app.get("/posts/search")
    @require_auth
    def search_posts():
        query = request.args.get("q", "").strip()
        if not 1 <= len(query) <= 64:
            return jsonify(
                error="La recherche doit contenir entre 1 et 64 caractères."
            ), 400
        limit = request.args.get("limit", "20")
        if not (limit.isascii() and limit.isdecimal() and 1 <= int(limit) <= MAX_LIMIT):
            return jsonify(error="limit doit être un entier entre 1 et 100."), 400
        posts = store.search(query, int(limit))
        return jsonify(posts=[public_post(post) for post in posts])

    @app.get("/posts/<int:post_id>/image")
    @require_auth
    def post_image(post_id):
        post = store.get(post_id) if 1 <= post_id <= MAX_ID else None
        key = post.get("image_key") if post else None
        data = photos.read(key) if key else None
        if data is None:
            return jsonify(error="Photo introuvable."), 404
        return Response(data, mimetype=images.mimetype(key))

    @app.errorhandler(Exception)
    def unexpected_error(_error):
        current_app.logger.exception("Erreur inattendue dans Posts.")
        return jsonify(error="Erreur interne du service des publications."), 500

    return app


def id_list(raw):
    values = raw.split(",")
    if not 1 <= len(values) <= MAX_AUTHORS or any(
        not value.isascii() or not value.isdecimal() or len(value) > 19
        for value in values
    ):
        return None
    ids = list(dict.fromkeys(int(value) for value in values))
    return ids if all(1 <= value <= MAX_ID for value in ids) else None


def public_post(post):
    return {
        "id": post["id"],
        "author_id": post["author_id"],
        "content": post["content"],
        "has_image": bool(post.get("image_key")),
        "created_at": post["created_at"],
    }
