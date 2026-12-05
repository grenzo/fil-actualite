"""Simulation éphémère du contrat Posts, sans remplacer le service de production."""

from datetime import datetime, timezone
from threading import Lock

from flask import Flask, Response, g, jsonify, request

from users.auth import require_auth


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
    posts = {}
    photos = {}
    lock = Lock()

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.post("/posts")
    @require_auth
    def publish():
        content = request.form.get("content", "").strip()
        if not 1 <= len(content) <= 5000:
            return jsonify(error="Le texte doit contenir de 1 à 5 000 caractères."), 400
        photo = request.files.get("photo")
        image = photo.read(5 * 1024 * 1024 + 1) if photo and photo.filename else None
        if image is not None and (
            not image
            or len(image) > 5 * 1024 * 1024
            or photo.mimetype not in {"image/png", "image/jpeg", "image/webp"}
        ):
            return jsonify(error="Photo invalide."), 400
        with lock:
            post_id = len(posts) + 1
            post = {
                "id": post_id,
                "author_id": g.user_id,
                "content": content,
                "has_image": image is not None,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            posts[post_id] = post
            if image is not None:
                photos[post_id] = (image, photo.mimetype)
        return jsonify(post=post), 201

    @app.get("/posts")
    @require_auth
    def list_posts():
        try:
            authors = {
                int(value) for value in request.args.get("authors", "").split(",")
            }
            limit = min(50, max(1, int(request.args.get("limit", "50"))))
        except ValueError:
            return jsonify(error="Les auteurs ou la limite sont invalides."), 400
        with lock:
            result = [
                dict(post) for post in posts.values() if post["author_id"] in authors
            ]
        return jsonify(
            posts=sorted(result, key=lambda post: post["created_at"], reverse=True)[
                :limit
            ]
        )

    @app.get("/posts/<int:post_id>/image")
    @require_auth
    def image(post_id):
        with lock:
            photo = photos.get(post_id)
        if photo is None:
            return jsonify(error="Photo introuvable."), 404
        return Response(photo[0], mimetype=photo[1])

    return app
