"""Mêmes routes Users, sur l'adaptateur DynamoDB simulé par moto."""

import secrets

import boto3
import pytest
from moto import mock_aws

from users.app import create_app

PASSWORD = "un mot de passe solide"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-3")
    with mock_aws():
        boto3.resource("dynamodb").create_table(
            TableName="users",
            BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
        )
        app = create_app(
            {
                "TESTING": True,
                "JWT_SECRET": secrets.token_hex(32),
                "USERS_TABLE": "users",
            }
        )
        yield app.test_client()


def register(client, username, email=None, password=PASSWORD):
    return client.post(
        "/register",
        json={
            "username": username,
            "email": email or f"{username}@example.test",
            "password": password,
        },
    )


def login(client, username, password=PASSWORD):
    return client.post("/login", json={"username": username, "password": password})


def test_accounts_profiles_search_and_password(client):
    assert register(client, "Felipe").json["user"]["id"] == 1
    assert register(client, "alex").json["user"]["id"] == 2
    assert register(client, "FELIPE", "autre@example.test").status_code == 409
    assert register(client, "autre", "felipe@EXAMPLE.test").status_code == 409
    # Les inscriptions refusées consomment un identifiant (3 et 4) : les trous sont normaux.
    assert register(client, "enzo").json["user"]["id"] == 5

    session = login(client, "felipe@example.test")
    assert session.status_code == 200
    headers = {"Authorization": "Bearer " + session.json["token"]}
    assert login(client, "FELIPE").status_code == 200
    assert login(client, "felipe", "mauvais mot de passe").status_code == 401

    profile = client.get("/users/1", headers=headers).json["user"]
    assert set(profile) == {"id", "username", "created_at"}
    assert client.get("/users/3", headers=headers).status_code == 404
    names = client.get("/users?ids=5,1,2,99", headers=headers).json["users"]
    assert [user["username"] for user in names] == ["alex", "enzo", "Felipe"]
    found = client.get("/users?search=LI", headers=headers).json["users"]
    assert [user["username"] for user in found] == ["Felipe"]

    new = "une nouvelle phrase secrète"
    changed = client.put(
        "/me/password",
        json={"old_password": PASSWORD, "new_password": new},
        headers=headers,
    )
    assert changed.status_code == 204
    assert login(client, "felipe").status_code == 401
    assert login(client, "felipe", new).status_code == 200
