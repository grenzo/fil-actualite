import io
import secrets

import boto3
import pytest
from moto import mock_aws
from PIL import Image

from posts import images, storage
from posts.app import create_app
from posts.storage import DynamoPosts
from users.auth import issue_token

SECRET = secrets.token_hex(32)


def picture(fmt="PNG", size=(4, 3)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "teal").save(buffer, fmt)
    return buffer.getvalue()


@pytest.fixture
def app(tmp_path):
    return create_app(
        {
            "TESTING": True,
            "JWT_SECRET": SECRET,
            "DB_PATH": str(tmp_path / "posts.db"),
            "PHOTOS_DIR": str(tmp_path / "photos"),
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


def auth(app, user_id=1):
    with app.app_context():
        return {"Authorization": "Bearer " + issue_token(user_id, f"user{user_id}")}


def publish(client, headers, content="Bonjour", photo=None, filename="photo.png"):
    data: dict = {"content": content}
    if photo is not None:
        data["photo"] = (io.BytesIO(photo), filename)
    return client.post(
        "/posts", data=data, headers=headers, content_type="multipart/form-data"
    )


def test_health_is_public(client):
    assert client.get("/health").json == {"status": "ok"}


@pytest.mark.parametrize("path", ["/posts?authors=1", "/posts/1/image"])
def test_routes_require_a_valid_token(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer faux"}).status_code == 401


def test_author_comes_from_token_not_from_body(app, client):
    response = client.post(
        "/posts",
        data={"content": "  Salut  ", "author_id": "99"},
        headers=auth(app, 7),
    )
    assert response.status_code == 201
    post = response.json["post"]
    assert post["author_id"] == 7 and post["content"] == "Salut"
    assert post["has_image"] is False
    assert set(post) == {"id", "author_id", "content", "has_image", "created_at"}
    assert response.headers["Location"] == f"/posts/{post['id']}"


@pytest.mark.parametrize("content", ["", "   ", "x" * 5001])
def test_rejects_empty_or_too_long_text(app, client, content):
    assert publish(client, auth(app), content).status_code == 400


@pytest.mark.parametrize(
    "fmt,mimetype",
    [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")],
)
def test_photo_round_trip_keeps_bytes_and_type(app, client, fmt, mimetype):
    photo = picture(fmt)
    response = publish(client, auth(app), photo=photo, filename="sans-extension")
    assert response.status_code == 201 and response.json["post"]["has_image"] is True
    image = client.get(
        f"/posts/{response.json['post']['id']}/image", headers=auth(app, 2)
    )
    assert image.status_code == 200
    assert image.mimetype == mimetype and image.data == photo


@pytest.mark.parametrize(
    "photo",
    [
        b"pas une image",
        b"\x89PNG\r\n\x1a\n" + b"contenu corrompu",
        b"GIF89a" + b"\x00" * 20,
        b"",
    ],
)
def test_rejects_invalid_photos_without_storing_anything(app, client, tmp_path, photo):
    assert publish(client, auth(app), photo=photo).status_code == 400
    assert not any((tmp_path / "photos").iterdir())


def test_rejects_huge_dimensions(app, client, monkeypatch):
    monkeypatch.setattr(images, "MAX_IMAGE_PIXELS", 100)
    assert publish(client, auth(app), photo=picture(size=(20, 20))).status_code == 400


def test_rejects_oversized_request(app, client):
    response = publish(client, auth(app), photo=b"\x89PNG" + b"0" * (6 * 1024 * 1024))
    assert response.status_code == 413 and "error" in response.json


def test_removes_photo_when_saving_the_post_fails(app, client, tmp_path, monkeypatch):
    def broken(*_args):
        raise RuntimeError("base indisponible")

    monkeypatch.setattr(storage.Posts, "create", broken)
    assert publish(client, auth(app), photo=picture()).status_code == 500
    assert not any((tmp_path / "photos").iterdir())


def test_lists_authors_newest_first_with_limit(app, client):
    for author, text in [(1, "a1"), (2, "b1"), (3, "c1"), (1, "a2"), (2, "b2")]:
        publish(client, auth(app, author), text)
    response = client.get("/posts?authors=2,1,2&limit=3", headers=auth(app, 9))
    assert response.status_code == 200
    assert [post["content"] for post in response.json["posts"]] == ["b2", "a2", "b1"]
    everything = client.get("/posts?authors=1,2", headers=auth(app, 9)).json["posts"]
    assert len(everything) == 4


@pytest.mark.parametrize(
    "query",
    [
        "",
        "authors=",
        "authors=abc",
        "authors=1,,2",
        "authors=+1",
        "authors=0",
        "authors=１２",
        "authors=99999999999999999999",
        "authors=" + ",".join(str(n) for n in range(1, 102)),
        "authors=1&limit=0",
        "authors=1&limit=101",
        "authors=1&limit=abc",
        "authors=1&limit=-1",
    ],
)
def test_rejects_invalid_list_parameters(app, client, query):
    response = client.get("/posts?" + query, headers=auth(app))
    assert response.status_code == 400 and "error" in response.json


def test_search_finds_words_in_any_author_posts(app, client):
    publish(client, auth(app, 1), "Randonnée dans le Vercors")
    publish(client, auth(app, 2), "Le VERCORS sous la neige")
    publish(client, auth(app, 3), "Rien à voir")
    publish(client, auth(app, 3), "100% garanti")
    response = client.get("/posts/search?q=vercors", headers=auth(app, 9))
    assert response.status_code == 200
    assert [post["content"] for post in response.json["posts"]] == [
        "Le VERCORS sous la neige",
        "Randonnée dans le Vercors",
    ]
    assert set(response.json["posts"][0]) == {
        "id",
        "author_id",
        "content",
        "has_image",
        "created_at",
    }
    limited = client.get("/posts/search?q=vercors&limit=1", headers=auth(app))
    assert len(limited.json["posts"]) == 1
    # % et _ sont cherchés littéralement, pas comme des jokers SQL.
    percent = client.get("/posts/search?q=%25", headers=auth(app)).json["posts"]
    assert [post["content"] for post in percent] == ["100% garanti"]
    assert client.get("/posts/search?q=_", headers=auth(app)).json["posts"] == []


@pytest.mark.parametrize(
    "query", ["", "q=", "q=%20%20", "q=" + "x" * 65, "q=a&limit=0"]
)
def test_search_rejects_invalid_parameters(app, client, query):
    response = client.get("/posts/search?" + query, headers=auth(app))
    assert response.status_code == 400 and "error" in response.json


def test_search_requires_a_token(client):
    assert client.get("/posts/search?q=a").status_code == 401


def test_missing_image_is_404(app, client):
    post = publish(client, auth(app)).json["post"]
    assert (
        client.get(f"/posts/{post['id']}/image", headers=auth(app)).status_code == 404
    )
    assert client.get("/posts/999/image", headers=auth(app)).status_code == 404


@mock_aws
def test_dynamodb_and_s3_backends(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-3")
    dynamodb = boto3.resource("dynamodb")
    dynamodb.create_table(
        TableName="posts",
        BillingMode="PAY_PER_REQUEST",
        KeySchema=[
            {"AttributeName": "author_id", "KeyType": "HASH"},
            {"AttributeName": "created_at", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "author_id", "AttributeType": "N"},
            {"AttributeName": "created_at", "AttributeType": "S"},
            {"AttributeName": "id", "AttributeType": "N"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "by-id",
                "KeySchema": [{"AttributeName": "id", "KeyType": "HASH"}],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )
    boto3.client("s3").create_bucket(
        Bucket="photos", CreateBucketConfiguration={"LocationConstraint": "eu-west-3"}
    )
    app = create_app(
        {
            "TESTING": True,
            "JWT_SECRET": SECRET,
            "POSTS_TABLE": "posts",
            "PHOTOS_BUCKET": "photos",
        }
    )
    client = app.test_client()
    photo = picture("JPEG")
    first = publish(client, auth(app, 1), "premier", photo=photo).json["post"]
    publish(client, auth(app, 2), "deuxième")
    publish(client, auth(app, 3), "autre auteur")
    found = client.get("/posts/search?q=DEUX", headers=auth(app)).json["posts"]
    assert [post["content"] for post in found] == ["deuxième"]
    assert 1 <= first["id"] <= 2**63 - 1
    posts = client.get("/posts?authors=1,2", headers=auth(app)).json["posts"]
    assert [post["content"] for post in posts] == ["deuxième", "premier"]
    assert all(isinstance(post["id"], int) for post in posts)
    image = client.get(f"/posts/{first['id']}/image", headers=auth(app))
    assert image.data == photo and image.mimetype == "image/jpeg"
    keys = [
        o["Key"]
        for o in boto3.client("s3").list_objects_v2(Bucket="photos")["Contents"]
    ]
    assert len(keys) == 1 and keys[0].startswith("photos/")


def test_dynamo_ids_are_increasing():
    ids = [DynamoPosts.new_id() for _ in range(3)]
    assert all(0 < value < 2**63 for value in ids)
    assert ids[0] >> 20 <= ids[-1] >> 20
