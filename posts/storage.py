"""Accès aux publications : SQLite en local, DynamoDB sur AWS, avec la même interface."""

import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError

FIELDS = ("id", "author_id", "content", "image_key", "created_at")

# Une recherche lit au plus 5 pages DynamoDB (1 Mo chacune), même sans résultat.
MAX_SCAN_PAGES = 5


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def newest_first(posts, limit):
    return sorted(
        posts, key=lambda post: (post["created_at"], post["id"]), reverse=True
    )[:limit]


class Posts:
    def __init__(self, path):
        self.path = str(path)

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def init_db(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    author_id INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    image_key TEXT,
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS posts_by_author ON posts (author_id, created_at DESC)"
            )

    def create(self, author_id, content, image_key=None):
        with self.connection() as connection:
            cursor = connection.execute(
                "INSERT INTO posts (author_id, content, image_key, created_at) VALUES (?, ?, ?, ?)",
                (author_id, content, image_key, now()),
            )
            row = connection.execute(
                "SELECT * FROM posts WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return dict(row)

    def get(self, post_id):
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM posts WHERE id = ?", (post_id,)
            ).fetchone()
        return dict(row) if row else None

    def by_authors(self, author_ids, limit):
        placeholders = ",".join("?" for _ in author_ids)
        with self.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM posts WHERE author_id IN ({placeholders}) "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (*author_ids, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def search(self, query, limit):
        # lower() de SQLite ne connaît que l'ASCII : on compare en minuscules Unicode avec Python.
        with self.connection() as connection:
            connection.create_function(
                "unicode_lower", 1, str.lower, deterministic=True
            )
            rows = connection.execute(
                "SELECT * FROM posts WHERE instr(unicode_lower(content), ?) > 0 "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (query.lower(), limit),
            ).fetchall()
        return [dict(row) for row in rows]


class DynamoPosts:
    """Table à clé de partition author_id et clé de tri created_at, index by-id sur id."""

    def __init__(self, table_name, resource=None):
        self.table = (resource or boto3.resource("dynamodb")).Table(table_name)

    def init_db(self):
        pass

    @staticmethod
    def new_id():
        # Millisecondes depuis 2020 suivies de 20 bits aléatoires : unique, croissant, < 2**63.
        millis = int(time.time() * 1000) - 1_577_836_800_000
        return (millis << 20) | secrets.randbits(20)

    @staticmethod
    def _post(item):
        post = {key: item.get(key) for key in FIELDS}
        post["id"] = int(post["id"])
        post["author_id"] = int(post["author_id"])
        return post

    def create(self, author_id, content, image_key=None):
        for _ in range(5):
            item = {
                "id": self.new_id(),
                "author_id": author_id,
                "content": content,
                "content_lower": content.lower(),
                "created_at": now(),
            }
            if image_key:
                item["image_key"] = image_key
            try:
                self.table.put_item(
                    Item=item, ConditionExpression="attribute_not_exists(created_at)"
                )
            except ClientError as error:
                if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
                continue
            return self._post(item)
        raise RuntimeError("Impossible d'attribuer une date unique à la publication.")

    def get(self, post_id):
        items = self.table.query(
            IndexName="by-id", KeyConditionExpression=Key("id").eq(post_id), Limit=1
        )["Items"]
        return self._post(items[0]) if items else None

    def by_authors(self, author_ids, limit):
        posts = []
        for author_id in author_ids:
            items = self.table.query(
                KeyConditionExpression=Key("author_id").eq(author_id),
                ScanIndexForward=False,
                Limit=limit,
            )["Items"]
            posts.extend(self._post(item) for item in items)
        return newest_first(posts, limit)

    def search(self, query, limit):
        # Pas d'index plein texte dans DynamoDB : Scan filtré, arrêté dès que la limite est atteinte.
        options = {
            "FilterExpression": Attr("content_lower").contains(query.lower())
            | Attr("content").contains(query),
            "ProjectionExpression": "id, author_id, content, image_key, created_at",
        }
        posts = []
        for _ in range(MAX_SCAN_PAGES):
            if len(posts) >= limit:
                break
            page = self.table.scan(**options)
            posts.extend(self._post(item) for item in page["Items"])
            if "LastEvaluatedKey" not in page:
                break
            options["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return newest_first(posts, limit)


def from_config(config):
    if config.get("POSTS_TABLE"):
        return DynamoPosts(config["POSTS_TABLE"])
    return Posts(config["DB_PATH"])
