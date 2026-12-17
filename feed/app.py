"""API des abonnements et du fil d'actualité."""

import os
from pathlib import Path

import requests
from flask import Flask, current_app, g, jsonify, request
from werkzeug.exceptions import HTTPException

from . import storage
from .auth import get_jwt_secret, require_auth

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_FOLLOWS = 100
MAX_ID = 2**63 - 1


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        JWT_SECRET=os.environ.get("JWT_SECRET"),
        DB_PATH=os.environ.get("DB_PATH", str(Path(app.instance_path) / "feed.db")),
        FEED_TABLE=os.environ.get("FEED_TABLE"),
        POSTS_URL=os.environ.get("POSTS_URL", "http://posts:5000"),
        POSTS_TIMEOUT=float(os.environ.get("POSTS_TIMEOUT", "3")),
    )
    app.config.update(config or {})
    with app.app_context():
        get_jwt_secret()
    store = app.config.get("FEED_STORAGE") or storage.from_config(app.config)
    store.init_db()
    posts_url = app.config["POSTS_URL"].rstrip("/")
    http = requests.Session()
    http.trust_env = False

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.put("/follows/<int:user_id>")
    @require_auth
    def follow(user_id):
        if not 1 <= user_id <= MAX_ID:
            return jsonify(error="Utilisateur invalide."), 400
        if user_id == g.user_id:
            return jsonify(error="Impossible de se suivre soi-même."), 400
        followed = store.followed_ids(g.user_id)
        # Posts accepte au plus 100 auteurs par requête : le fil ne peut pas en suivre plus.
        if user_id not in followed and len(followed) >= MAX_FOLLOWS:
            return jsonify(error="Tu suis déjà 100 comptes, le maximum."), 400
        store.follow(g.user_id, user_id)
        return "", 204

    @app.delete("/follows/<int:user_id>")
    @require_auth
    def unfollow(user_id):
        if 1 <= user_id <= MAX_ID:
            store.unfollow(g.user_id, user_id)
        return "", 204

    @app.get("/follows")
    @require_auth
    def follows():
        return jsonify(follows=store.followed_ids(g.user_id))

    @app.get("/feed")
    @require_auth
    def feed():
        limit = request.args.get("limit", str(DEFAULT_LIMIT))
        if not (limit.isascii() and limit.isdecimal() and 1 <= int(limit) <= MAX_LIMIT):
            return jsonify(error="limit doit être un entier entre 1 et 100."), 400
        authors = store.followed_ids(g.user_id)
        if not authors:
            return jsonify(posts=[])
        try:
            response = http.get(
                posts_url + "/posts",
                params={"authors": ",".join(map(str, authors)), "limit": int(limit)},
                headers={"Authorization": f"Bearer {g.token}"},
                timeout=current_app.config["POSTS_TIMEOUT"],
                allow_redirects=False,
            )
            response.raise_for_status()
            posts = response.json()["posts"]
            posts.sort(key=lambda post: (post["created_at"], post["id"]), reverse=True)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            current_app.logger.warning("Posts indisponible pour le fil.", exc_info=True)
            return jsonify(error="Le service des publications ne répond pas."), 503
        return jsonify(posts=posts)

    return app
