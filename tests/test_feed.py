import secrets

import boto3
import pytest
import requests
from moto import mock_aws

from feed.app import create_app
from users.auth import issue_token

SECRET = secrets.token_hex(32)


class FakePosts:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.result, Exception):
            raise self.result
        return self

    def raise_for_status(self):
        pass

    def json(self):
        return self.result


@pytest.fixture
def app(tmp_path):
    return create_app(
        {"TESTING": True, "JWT_SECRET": SECRET, "DB_PATH": str(tmp_path / "feed.db")}
    )


@pytest.fixture
def client(app):
    return app.test_client()


def auth(app, user_id=1):
    with app.app_context():
        return {"Authorization": "Bearer " + issue_token(user_id, f"user{user_id}")}


def test_health_is_public(client):
    assert client.get("/health").json == {"status": "ok"}


@pytest.mark.parametrize(
    "method,path", [("get", "/follows"), ("get", "/feed"), ("put", "/follows/2")]
)
def test_routes_require_a_valid_token(client, method, path):
    assert getattr(client, method)(path).status_code == 401
    bad = {"Authorization": "Bearer faux"}
    assert getattr(client, method)(path, headers=bad).status_code == 401


def test_follow_is_idempotent_and_unfollow_removes(app, client):
    alice = auth(app)
    assert client.put("/follows/2", headers=alice).status_code == 204
    assert client.put("/follows/2", headers=alice).status_code == 204
    assert client.put("/follows/3", headers=alice).status_code == 204
    assert client.get("/follows", headers=alice).json == {"follows": [2, 3]}
    assert client.delete("/follows/2", headers=alice).status_code == 204
    assert client.delete("/follows/2", headers=alice).status_code == 204
    assert client.get("/follows", headers=alice).json == {"follows": [3]}
    assert client.get("/follows", headers=auth(app, 3)).json == {"follows": []}


def test_cannot_follow_oneself(app, client):
    assert client.put("/follows/1", headers=auth(app)).status_code == 400


def test_follow_limit_matches_posts_authors_limit(app, client):
    alice = auth(app)
    for user_id in range(2, 102):
        assert client.put(f"/follows/{user_id}", headers=alice).status_code == 204
    assert client.put("/follows/500", headers=alice).status_code == 400
    assert client.put("/follows/50", headers=alice).status_code == 204


def test_empty_feed_does_not_call_posts(app, client, monkeypatch):
    fake = FakePosts({"posts": []})
    monkeypatch.setattr(
        requests.Session, "get", lambda self, url, **kw: fake(url, **kw)
    )
    assert client.get("/feed", headers=auth(app)).json == {"posts": []}
    assert fake.calls == []


def test_feed_forwards_token_and_sorts_newest_first(app, client, monkeypatch):
    fake = FakePosts(
        {
            "posts": [
                {
                    "id": 1,
                    "author_id": 2,
                    "content": "ancien",
                    "created_at": "2026-12-01T10:00:00+00:00",
                },
                {
                    "id": 2,
                    "author_id": 3,
                    "content": "récent",
                    "created_at": "2026-12-02T10:00:00+00:00",
                },
            ]
        }
    )
    monkeypatch.setattr(
        requests.Session, "get", lambda self, url, **kw: fake(url, **kw)
    )
    alice = auth(app)
    client.put("/follows/2", headers=alice)
    client.put("/follows/3", headers=alice)
    response = client.get("/feed?limit=10", headers=alice)
    assert [post["content"] for post in response.json["posts"]] == ["récent", "ancien"]
    url, kwargs = fake.calls[0]
    assert url == "http://posts:5000/posts"
    assert kwargs["params"] == {"authors": "2,3", "limit": 10}
    assert kwargs["headers"] == alice
    assert kwargs["timeout"] == 3


@pytest.mark.parametrize("limit", ["0", "101", "abc", "-1"])
def test_feed_rejects_invalid_limit(app, client, limit):
    assert client.get("/feed?limit=" + limit, headers=auth(app)).status_code == 400


@pytest.mark.parametrize(
    "result",
    [requests.ConnectionError(), requests.Timeout(), {"autre": []}, {"posts": [{}]}],
)
def test_feed_returns_503_when_posts_fails(app, client, monkeypatch, result):
    fake = FakePosts(result)
    monkeypatch.setattr(
        requests.Session, "get", lambda self, url, **kw: fake(url, **kw)
    )
    client.put("/follows/2", headers=auth(app))
    response = client.get("/feed", headers=auth(app))
    assert response.status_code == 503 and "error" in response.json


@mock_aws
def test_dynamodb_backend(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-3")
    boto3.resource("dynamodb").create_table(
        TableName="feed",
        BillingMode="PAY_PER_REQUEST",
        KeySchema=[
            {"AttributeName": "follower_id", "KeyType": "HASH"},
            {"AttributeName": "followed_id", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "follower_id", "AttributeType": "N"},
            {"AttributeName": "followed_id", "AttributeType": "N"},
        ],
    )
    app = create_app({"TESTING": True, "JWT_SECRET": SECRET, "FEED_TABLE": "feed"})
    client = app.test_client()
    alice = auth(app)
    for user_id in (5, 2, 5, 9):
        assert client.put(f"/follows/{user_id}", headers=alice).status_code == 204
    client.delete("/follows/9", headers=alice)
    assert client.get("/follows", headers=alice).json == {"follows": [5, 2]}
