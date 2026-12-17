"""Contrat JWT commun aux quatre services. Source : users/auth.py."""

import os
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import current_app, g, jsonify, request


def get_jwt_secret():
    secret = current_app.config.get("JWT_SECRET") or os.environ.get("JWT_SECRET", "")
    if (
        not isinstance(secret, str)
        or len(secret.encode("utf-8")) < 32
        or secret == "a-remplacer"
    ):
        raise RuntimeError("JWT_SECRET doit contenir au moins 32 octets aléatoires.")
    return secret


def issue_token(user_id, username):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user_id),
            "username": username,
            "iat": now,
            "exp": now + timedelta(hours=1),
        },
        get_jwt_secret(),
        algorithm="HS256",
    )


def decode_token(token):
    if not isinstance(token, str) or not token or len(token) > 8192:
        raise jwt.InvalidTokenError("Jeton invalide.")
    try:
        payload = jwt.decode(
            token,
            get_jwt_secret(),
            algorithms=["HS256"],
            options={"require": ["sub", "username", "exp"]},
        )
    except (TypeError, ValueError, OverflowError) as error:
        raise jwt.InvalidTokenError("Jeton invalide.") from error
    subject = payload["sub"]
    if (
        not isinstance(subject, str)
        or not subject.isascii()
        or not subject.isdecimal()
        or len(subject) > 19
        or not 1 <= int(subject) <= 2**63 - 1
        or not isinstance(payload["username"], str)
        or not 1 <= len(payload["username"]) <= 32
        or not isinstance(payload["exp"], int)
        or isinstance(payload["exp"], bool)
    ):
        raise jwt.InvalidTokenError("Identité invalide.")
    return payload


def require_auth(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return jsonify(error="Jeton manquant."), 401
        try:
            payload = decode_token(token)
        except jwt.InvalidTokenError:
            return jsonify(error="Jeton invalide ou expiré."), 401
        g.user_id = int(payload["sub"])
        g.username = payload["username"]
        g.token = token
        return view(*args, **kwargs)

    return wrapper
