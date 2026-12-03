"""Vérification du JWT.

Version provisoire : elle sera remplacée par le auth.py commun fourni par Users (partie 1).
"""
import os
from functools import wraps

import jwt
from flask import g, jsonify, request


def require_auth(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return jsonify(error="Jeton manquant"), 401
        token = header.removeprefix("Bearer ")
        try:
            payload = jwt.decode(
                token,
                os.environ["JWT_SECRET"],
                algorithms=["HS256"],
                options={"require": ["sub", "exp"]},
            )
            g.user_id = int(payload["sub"])
        except (jwt.InvalidTokenError, ValueError):
            return jsonify(error="Jeton invalide ou expiré"), 401
        g.username = payload.get("username")
        g.token = token
        return view(*args, **kwargs)

    return wrapper
