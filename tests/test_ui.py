import io
import re
import secrets
import time

import jwt
import pytest
import requests

from ui.app import create_app
from ui.clients import ServiceError, Services


@pytest.fixture
def app():
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": secrets.token_hex(32),
            "JWT_SECRET": secrets.token_hex(32),
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, path="/login"):
    page = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


def authenticate(app, client, expires=3600):
    token = jwt.encode(
        {"sub": "1", "username": "alex", "exp": int(time.time()) + expires},
        app.config["JWT_SECRET"],
        algorithm="HS256",
    )
    client.set_cookie("access_token", token)
    return token


def test_login_is_csrf_protected_and_cookie_is_http_only(app, client, monkeypatch):
    api = app.extensions["services"]
    token = jwt.encode(
        {"sub": "1", "username": "alex", "exp": int(time.time()) + 3600},
        app.config["JWT_SECRET"],
        algorithm="HS256",
    )
    calls = []

    def login(*args, **kwargs):
        calls.append((args, kwargs))
        return {"token": token}

    monkeypatch.setattr(api, "json", login)
    assert (
        client.post(
            "/login", data={"username": "alex", "password": "anything"}
        ).status_code
        == 400
    )
    assert not calls
    response = client.post(
        "/login",
        data={"csrf_token": csrf(client), "username": "alex", "password": "anything"},
    )
    assert response.status_code == 303
    cookie = next(
        value
        for value in response.headers.getlist("Set-Cookie")
        if value.startswith("access_token=")
    )
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert token not in response.get_data(as_text=True)
    assert calls[0][1]["json"] == {"username": "alex", "password": "anything"}


def test_protected_pages_redirect_and_expired_cookie_is_cleared(app, client):
    assert client.get("/").status_code == 302
    authenticate(app, client, expires=-1)
    response = client.get("/following")
    assert response.status_code == 302
    assert any(
        "access_token=;" in value for value in response.headers.getlist("Set-Cookie")
    )


def test_feed_escapes_content_resolves_authors_and_keeps_photos_on_ui(
    app, client, monkeypatch
):
    token = authenticate(app, client)
    calls = []

    def respond(service, method, path, received_token=None, **kwargs):
        calls.append((service, received_token))
        if service == "feed":
            return {
                "posts": [
                    {
                        "id": 4,
                        "author_id": 2,
                        "content": "<script>alert(1)</script>",
                        "has_image": True,
                        "created_at": "2026-12-01T10:00:00+00:00",
                    }
                ]
            }
        return {"users": [{"id": 2, "username": "felipe"}]}

    monkeypatch.setattr(app.extensions["services"], "json", respond)
    response = client.get("/")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert "felipe" in html and 'src="/posts/4/image"' in html
    assert all(received == token for _, received in calls)
    assert "http://posts" not in html and "http://users" not in html


def test_search_shows_profiles_and_matching_posts(app, client, monkeypatch):
    token = authenticate(app, client)
    calls = []

    def respond(service, method, path, received_token=None, **kwargs):
        calls.append((service, path, kwargs.get("params"), received_token))
        if service == "posts":
            return {
                "posts": [
                    {
                        "id": 7,
                        "author_id": 3,
                        "content": "Sortie au <b>Vercors</b>",
                        "has_image": False,
                        "created_at": "2026-12-01T10:00:00+00:00",
                    }
                ]
            }
        if kwargs.get("params", {}).get("search"):
            return {"users": []}
        return {"users": [{"id": 3, "username": "lea"}]}

    monkeypatch.setattr(app.extensions["services"], "json", respond)
    html = client.get("/search?q=vercors").get_data(as_text=True)
    assert "Aucun profil ne correspond" in html
    assert "Sortie au &lt;b&gt;Vercors&lt;/b&gt;" in html and "lea" in html
    assert ("posts", "/posts/search", {"q": "vercors", "limit": 20}, token) in calls
    empty = client.get("/search").get_data(as_text=True)
    assert "Que cherchez-vous" in empty


def test_service_unavailability_has_an_explicit_error(app, client, monkeypatch):
    authenticate(app, client)

    def unavailable(*args, **kwargs):
        raise ServiceError("Le service ne répond pas.")

    monkeypatch.setattr(app.extensions["services"], "json", unavailable)
    response = client.get("/")
    assert response.status_code == 503
    assert "Le service ne répond pas." in response.get_data(as_text=True)


def test_malformed_service_response_is_reported(app, client, monkeypatch):
    authenticate(app, client)
    monkeypatch.setattr(
        app.extensions["services"], "json", lambda *a, **k: {"posts": [None]}
    )
    assert client.get("/").status_code == 503


def test_bad_old_password_keeps_password_form_visible(app, client, monkeypatch):
    authenticate(app, client)

    def reject(*args, **kwargs):
        raise ServiceError("L'ancien mot de passe est incorrect.", 401)

    monkeypatch.setattr(app.extensions["services"], "json", reject)
    response = client.post(
        "/account/password",
        data={
            "csrf_token": csrf(client, "/account/password"),
            "old_password": "incorrect",
            "new_password": "un nouveau mot de passe",
            "password_confirmation": "un nouveau mot de passe",
        },
    )
    assert response.status_code == 401
    assert "incorrect" in response.get_data(as_text=True)
    assert client.get_cookie("access_token") is not None


def test_logout_is_post_only_and_requires_csrf(app, client):
    authenticate(app, client)
    assert client.get("/logout").status_code == 405
    assert client.post("/logout").status_code == 400
    response = client.post("/logout", data={"csrf_token": csrf(client, "/publish")})
    assert response.status_code == 303
    assert client.get_cookie("access_token") is None


def test_photo_upload_is_forwarded_without_exposing_other_services(
    app, client, monkeypatch
):
    token = authenticate(app, client)
    calls = []

    def publish(*args, **kwargs):
        calls.append((args, kwargs))
        return {"post": {"id": 1}}

    monkeypatch.setattr(app.extensions["services"], "json", publish)
    response = client.post(
        "/publish",
        data={
            "csrf_token": csrf(client, "/publish"),
            "content": "Bonjour",
            "photo": (io.BytesIO(b"image"), "photo.png", "image/png"),
        },
    )
    assert response.status_code == 303
    assert calls[0][0] == ("posts", "POST", "/posts", token)
    assert calls[0][1]["files"]["photo"][0] == "photo.png"


def test_unsupported_upload_never_reaches_posts(app, client, monkeypatch):
    authenticate(app, client)
    calls = []
    monkeypatch.setattr(
        app.extensions["services"], "json", lambda *a, **k: calls.append(a)
    )
    response = client.post(
        "/publish",
        data={
            "csrf_token": csrf(client, "/publish"),
            "content": "Bonjour",
            "photo": (io.BytesIO(b"<svg/>"), "photo.svg", "image/svg+xml"),
        },
    )
    assert response.status_code == 400
    assert not calls


def test_security_headers_and_secure_cookie_configuration(app, client, monkeypatch):
    response = client.get("/login")
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    app.config["SESSION_COOKIE_SECURE"] = True
    assert "Secure" in app.test_client().get("/login").headers["Set-Cookie"]


def test_http_client_bounds_wait_and_never_follows_redirects(monkeypatch):
    calls = []

    def timeout(self, *args, **kwargs):
        calls.append(kwargs)
        raise requests.Timeout

    monkeypatch.setattr(requests.Session, "request", timeout)
    api = Services({"users": "http://users:5000"}, timeout=5)
    with pytest.raises(ServiceError, match="ne répond pas"):
        api.json("users", "GET", "/users/1", "token")
    assert calls[0]["timeout"] == (2, 5)
    assert calls[0]["allow_redirects"] is False


def test_secrets_must_be_long_and_distinct():
    secret = secrets.token_hex(32)
    with pytest.raises(RuntimeError, match="UI_SECRET_KEY"):
        create_app({"SECRET_KEY": "court", "JWT_SECRET": secret})
    with pytest.raises(RuntimeError, match="différents"):
        create_app({"SECRET_KEY": secret, "JWT_SECRET": secret})


def test_unimplemented_service_returns_unavailable_instead_of_a_page_not_found(
    monkeypatch,
):
    response = requests.Response()
    response.status_code = 404
    response._content = b"<html>Not found</html>"
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: response)
    api = Services({"posts": "http://posts:5000"})
    with pytest.raises(ServiceError, match="publications") as failure:
        api.json("posts", "POST", "/posts", "token")
    assert failure.value.status == 503
