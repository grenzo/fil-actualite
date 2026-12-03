import os
import tempfile
import time

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "feed.db")
os.environ["JWT_SECRET"] = "secret-de-test-assez-long-pour-hs256"

import jwt
import pytest
import requests

import app as feed_app
import storage


def auth(user_id):
    token = jwt.encode(
        {"sub": str(user_id), "username": f"user{user_id}", "exp": int(time.time()) + 3600},
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DB_PATH", str(tmp_path / "feed.db"))
    storage.init_db()
    return feed_app.app.test_client()


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_jeton_obligatoire(client):
    assert client.get("/follows").status_code == 401
    assert client.get("/follows", headers={"Authorization": "Bearer faux"}).status_code == 401


def test_suivre_puis_ne_plus_suivre(client):
    assert client.put("/follows/2", headers=auth(1)).status_code == 204
    assert client.put("/follows/2", headers=auth(1)).status_code == 204  # idempotent
    assert client.put("/follows/3", headers=auth(1)).status_code == 204
    assert client.get("/follows", headers=auth(1)).get_json() == {"follows": [2, 3]}

    assert client.delete("/follows/2", headers=auth(1)).status_code == 204
    assert client.get("/follows", headers=auth(1)).get_json() == {"follows": [3]}


def test_refuse_de_se_suivre(client):
    assert client.put("/follows/1", headers=auth(1)).status_code == 400


def test_fil_vide_sans_abonnement(client):
    assert client.get("/feed", headers=auth(1)).get_json() == {"posts": []}


def test_fil_trie(client, monkeypatch):
    calls = []

    def fake_get(url, params, headers, timeout):
        calls.append((url, params, headers))
        return FakeResponse({"posts": [
            {"id": 1, "author_id": 2, "content": "ancien", "created_at": "2026-12-01T10:00:00+00:00"},
            {"id": 2, "author_id": 3, "content": "récent", "created_at": "2026-12-02T10:00:00+00:00"},
        ]})

    monkeypatch.setattr(feed_app.requests, "get", fake_get)
    alice = auth(1)
    client.put("/follows/2", headers=alice)
    client.put("/follows/3", headers=alice)

    posts = client.get("/feed", headers=alice).get_json()["posts"]

    assert [post["content"] for post in posts] == ["récent", "ancien"]
    url, params, headers = calls[0]
    assert url.endswith("/posts")
    assert params["authors"] == "2,3"
    assert headers == alice  # le JWT est transmis à Posts


def test_posts_indisponible(client, monkeypatch):
    def fake_get(*args, **kwargs):
        raise requests.ConnectionError

    monkeypatch.setattr(feed_app.requests, "get", fake_get)
    client.put("/follows/2", headers=auth(1))

    response = client.get("/feed", headers=auth(1))

    assert response.status_code == 503
    assert "error" in response.get_json()
