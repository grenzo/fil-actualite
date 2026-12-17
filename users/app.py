"""API des comptes et de l'authentification."""

import os
import re
from pathlib import Path

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import storage
from .auth import get_jwt_secret, issue_token, require_auth

USERNAME = re.compile(r"[\w.-]{3,32}\Z", re.UNICODE)
EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]+\.[^@\s]+\Z")
MAX_ID = 2**63 - 1


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        JWT_SECRET=os.environ.get("JWT_SECRET"),
        DB_PATH=os.environ.get("DB_PATH", str(Path(app.instance_path) / "users.db")),
        USERS_TABLE=os.environ.get("USERS_TABLE"),
        MAX_CONTENT_LENGTH=16 * 1024,
    )
    app.config.update(config or {})
    with app.app_context():
        get_jwt_secret()
    store = storage.from_config(app.config)
    store.init_db()
    app.extensions["users_storage"] = store
    dummy_hash = generate_password_hash(os.urandom(32).hex())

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

    @app.post("/register")
    def register():
        data = json_object()
        if data is None:
            return jsonify(error="Un objet JSON est attendu."), 400
        username = text(data, "username").strip()
        email = text(data, "email").strip().lower()
        password = text(data, "password")
        if not USERNAME.fullmatch(username):
            return jsonify(
                error="Le nom doit contenir 3 à 32 lettres, chiffres, points, tirets ou underscores."
            ), 400
        if len(email) > 254 or not EMAIL.fullmatch(email):
            return jsonify(error="L'adresse e-mail est invalide."), 400
        if not valid_password(password):
            return jsonify(
                error="Le mot de passe doit contenir entre 12 et 128 caractères."
            ), 400
        try:
            user = store.create(username, email, generate_password_hash(password))
        except storage.DuplicateUser:
            return jsonify(
                error="Ce nom ou cette adresse e-mail est déjà utilisé."
            ), 409
        response = jsonify(user=public_user(user))
        response.headers["Location"] = f"/users/{user['id']}"
        return response, 201

    @app.post("/login")
    def login():
        data = json_object()
        if data is None:
            return jsonify(error="Un objet JSON est attendu."), 400
        username = text(data, "username").strip()
        password = text(data, "password")
        if not username or len(username) > 254 or not 1 <= len(password) <= 128:
            return jsonify(error="Identifiants invalides."), 401
        user = store.by_login(username)
        matches = check_password_hash(
            user["password_hash"] if user else dummy_hash, password
        )
        if user is None or not matches:
            return jsonify(error="Identifiants invalides."), 401
        return jsonify(
            token=issue_token(user["id"], user["username"]),
            token_type="Bearer",
            expires_in=3600,
            user=public_user(user),
        )

    @app.put("/me/password")
    @require_auth
    def password():
        data = json_object()
        if data is None:
            return jsonify(error="Un objet JSON est attendu."), 400
        old_password = text(data, "old_password")
        new_password = text(data, "new_password")
        if not 1 <= len(old_password) <= 128 or not valid_password(new_password):
            return jsonify(
                error="Le nouveau mot de passe doit contenir entre 12 et 128 caractères."
            ), 400
        user = store.by_id(g.user_id)
        if user is None or not check_password_hash(user["password_hash"], old_password):
            return jsonify(error="L'ancien mot de passe est incorrect."), 401
        if old_password == new_password:
            return jsonify(error="Choisis un mot de passe différent de l'ancien."), 400
        if not store.change_password(
            user["id"], user["password_hash"], generate_password_hash(new_password)
        ):
            return jsonify(
                error="Le mot de passe a changé entre-temps. Recommence."
            ), 409
        return "", 204

    @app.get("/users/<int:user_id>")
    @require_auth
    def user_profile(user_id):
        if not 1 <= user_id <= MAX_ID:
            return jsonify(error="Utilisateur introuvable."), 404
        user = store.by_id(user_id)
        if user is None:
            return jsonify(error="Utilisateur introuvable."), 404
        return jsonify(user=public_user(user))

    @app.get("/users")
    @require_auth
    def users():
        if "ids" in request.args and "search" in request.args:
            return jsonify(error="Utilise soit ids, soit search."), 400
        if "ids" in request.args:
            raw_ids = request.args["ids"].split(",")
            if not 1 <= len(raw_ids) <= 100 or any(
                not value.isascii()
                or not value.isdecimal()
                or len(value) > 19
                or not 1 <= int(value) <= MAX_ID
                for value in raw_ids
            ):
                return jsonify(
                    error="ids doit contenir de 1 à 100 identifiants positifs séparés par des virgules."
                ), 400
            rows = store.by_ids(list(dict.fromkeys(map(int, raw_ids))))
        else:
            query = request.args.get("search", "").strip()
            if not 1 <= len(query) <= 64:
                return jsonify(
                    error="La recherche doit contenir entre 1 et 64 caractères."
                ), 400
            rows = store.search(query)
        return jsonify(users=[public_user(user) for user in rows])

    return app


def text(data, key):
    value = data.get(key, "")
    return value if isinstance(value, str) else ""


def json_object():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def valid_password(password):
    return 12 <= len(password) <= 128


def public_user(user):
    return {key: user[key] for key in ("id", "username", "created_at")}
