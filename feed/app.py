import os

import requests
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

import storage
from auth import require_auth

POSTS_URL = os.environ.get("POSTS_URL", "http://posts:5000")
POSTS_TIMEOUT = 3  # secondes

app = Flask(__name__)
storage.init_db()


@app.errorhandler(HTTPException)
def http_error(e):
    return jsonify(error=e.description), e.code


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.put("/follows/<int:user_id>")
@require_auth
def follow(user_id):
    if user_id == g.user_id:
        return jsonify(error="Impossible de se suivre soi-même"), 400
    storage.follow(g.user_id, user_id)
    return "", 204


@app.delete("/follows/<int:user_id>")
@require_auth
def unfollow(user_id):
    storage.unfollow(g.user_id, user_id)
    return "", 204


@app.get("/follows")
@require_auth
def follows():
    return jsonify(follows=storage.followed_ids(g.user_id))


@app.get("/feed")
@require_auth
def feed():
    authors = storage.followed_ids(g.user_id)
    if not authors:
        return jsonify(posts=[])
    try:
        response = requests.get(
            f"{POSTS_URL}/posts",
            params={
                "authors": ",".join(map(str, authors)),
                "limit": request.args.get("limit", 50, type=int),
            },
            headers={"Authorization": f"Bearer {g.token}"},
            timeout=POSTS_TIMEOUT,
        )
        response.raise_for_status()
        posts = response.json()["posts"]
    except (requests.RequestException, KeyError, TypeError):
        return jsonify(error="Le service Posts ne répond pas"), 503
    posts.sort(key=lambda post: post["created_at"], reverse=True)
    return jsonify(posts=posts)
