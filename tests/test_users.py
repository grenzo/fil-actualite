import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import jwt
import pytest
from werkzeug.security import check_password_hash

from users.app import create_app
from users.storage import Users

PASSWORD = "un mot de passe solide"


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "DB_PATH": str(tmp_path / "users.db"),
            "JWT_SECRET": secrets.token_hex(32),
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, username="alex", email="alex@example.test", password=PASSWORD):
    return client.post(
        "/register", json={"username": username, "email": email, "password": password}
    )


def login(client, username="alex", password=PASSWORD):
    return client.post("/login", json={"username": username, "password": password})


def headers(client):
    register(client)
    return {"Authorization": "Bearer " + login(client).json["token"]}


def test_registration_hashes_password_and_never_discloses_it(app, client):
    response = register(client)
    assert response.status_code == 201
    assert response.headers["Location"] == "/users/1"
    assert set(response.json["user"]) == {"id", "username", "created_at"}
    row = app.extensions["users_storage"].by_id(1)
    assert row["password_hash"] != PASSWORD
    assert check_password_hash(row["password_hash"], PASSWORD)


@pytest.mark.parametrize(
    "username,email", [("ALEX", "other@example.test"), ("other", "ALEX@example.test")]
)
def test_duplicate_registration_is_case_insensitive(client, username, email):
    register(client)
    assert register(client, username, email).status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        [],
        None,
        {"username": 9},
        {"username": "ab"},
        {"username": "alex", "email": "faux", "password": PASSWORD},
        {"username": "alex", "email": "alex@example.test", "password": "court"},
    ],
)
def test_invalid_registration(client, payload):
    assert client.post("/register", json=payload).status_code == 400


def test_login_by_username_or_email_returns_the_shared_jwt(app, client):
    register(client)
    for identifier in ("ALEX", "alex@example.test"):
        response = login(client, identifier)
        assert response.status_code == 200
        payload = jwt.decode(
            response.json["token"], app.config["JWT_SECRET"], algorithms=["HS256"]
        )
        assert payload["sub"] == "1"
        assert payload["username"] == "alex"
        assert 3595 <= payload["exp"] - time.time() <= 3600
        assert response.json["expires_in"] == 3600
        assert "password" not in str(response.json)


def test_login_errors_do_not_reveal_if_an_account_exists(client):
    register(client)
    unknown = login(client, "unknown", "incorrect")
    wrong = login(client, password="incorrect")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json == wrong.json


def test_password_change_requires_old_password_and_preserves_other_accounts(client):
    auth = headers(client)
    register(client, "felipe", "felipe@example.test")
    assert (
        client.put(
            "/me/password",
            headers=auth,
            json={
                "old_password": "incorrect",
                "new_password": "un autre mot de passe",
            },
        ).status_code
        == 401
    )
    assert (
        client.put(
            "/me/password",
            headers=auth,
            json={
                "old_password": PASSWORD,
                "new_password": "un autre mot de passe",
            },
        ).status_code
        == 204
    )
    assert login(client).status_code == 401
    assert login(client, password="un autre mot de passe").status_code == 200
    assert login(client, "felipe").status_code == 200


def test_profiles_bulk_search_and_literal_wildcards(client):
    auth = headers(client)
    register(client, "alex_dev", "dev@example.test")
    profile = client.get("/users/1", headers=auth)
    assert profile.json["user"]["username"] == "alex"
    assert set(profile.json["user"]) == {"id", "username", "created_at"}
    assert len(client.get("/users?ids=1,2,2,999", headers=auth).json["users"]) == 2
    assert len(client.get("/users?search=alex", headers=auth).json["users"]) == 2
    assert len(client.get("/users?search=_", headers=auth).json["users"]) == 1
    assert client.get("/users?search=%25", headers=auth).json == {"users": []}
    assert client.get("/users/999", headers=auth).status_code == 404
    assert client.get("/users/9999999999999999999999", headers=auth).status_code == 404


@pytest.mark.parametrize(
    "query",
    [
        "ids=",
        "ids=1,x",
        "ids=0",
        "ids=-1",
        "ids=" + "9" * 100,
        "ids=1&search=alex",
        "search=",
        "search=" + "a" * 65,
    ],
)
def test_invalid_queries_are_rejected(client, query):
    assert client.get("/users?" + query, headers=headers(client)).status_code == 400


@pytest.mark.parametrize(
    "payload,algorithm",
    [
        ({"sub": "1", "username": "alex", "exp": 1}, "HS256"),
        ({"sub": "1", "username": "alex", "exp": 9999999999}, "HS384"),
        ({"sub": "1", "exp": 9999999999}, "HS256"),
        ({"sub": "-1", "username": "alex", "exp": 9999999999}, "HS256"),
        ({"sub": "9" * 100, "username": "alex", "exp": 9999999999}, "HS256"),
    ],
)
def test_rejects_expired_or_invalid_token_claims(app, client, payload, algorithm):
    token = jwt.encode(payload, app.config["JWT_SECRET"], algorithm=algorithm)
    assert (
        client.get("/users/1", headers={"Authorization": "Bearer " + token}).status_code
        == 401
    )


def test_missing_or_forged_token(client):
    assert client.get("/users/1").status_code == 401
    assert (
        client.get("/users/1", headers={"Authorization": "Bearer faux"}).status_code
        == 401
    )
    assert client.get("/health").json == {"status": "ok"}
    assert client.get("/inconnu").status_code == 404
    assert "error" in client.get("/inconnu").json


def test_a_long_secret_is_required(tmp_path, monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app({"JWT_SECRET": "court", "DB_PATH": str(tmp_path / "users.db")})


def test_multiple_workers_can_initialize_the_same_database(tmp_path):
    gate = Barrier(4)
    path = tmp_path / "shared.db"

    def initialize(_):
        store = Users(path)
        gate.wait(timeout=5)
        store.init_db()
        return store.by_id(1)

    with ThreadPoolExecutor(max_workers=4) as executor:
        assert list(executor.map(initialize, range(4))) == [None] * 4
