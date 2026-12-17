"""Accès aux abonnements : SQLite en local, DynamoDB sur AWS, avec la même interface."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Key


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Follows:
    def __init__(self, path):
        self.path = str(path)

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def init_db(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS follows (
                    follower_id INTEGER NOT NULL,
                    followed_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (follower_id, followed_id)
                )
            """)

    def follow(self, follower_id, followed_id):
        with self.connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO follows VALUES (?, ?, ?)",
                (follower_id, followed_id, now()),
            )

    def unfollow(self, follower_id, followed_id):
        with self.connection() as connection:
            connection.execute(
                "DELETE FROM follows WHERE follower_id = ? AND followed_id = ?",
                (follower_id, followed_id),
            )

    def followed_ids(self, follower_id):
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT followed_id FROM follows WHERE follower_id = ? ORDER BY created_at, followed_id",
                (follower_id,),
            ).fetchall()
        return [row[0] for row in rows]


class DynamoFollows:
    """Table à clé de partition follower_id et clé de tri followed_id."""

    def __init__(self, table_name, resource=None):
        self.table = (resource or boto3.resource("dynamodb")).Table(table_name)

    def init_db(self):
        pass

    def follow(self, follower_id, followed_id):
        # La clé composée rend l'opération idempotente ; on garde la première date.
        self.table.update_item(
            Key={"follower_id": follower_id, "followed_id": followed_id},
            UpdateExpression="SET created_at = if_not_exists(created_at, :now)",
            ExpressionAttributeValues={":now": now()},
        )

    def unfollow(self, follower_id, followed_id):
        self.table.delete_item(
            Key={"follower_id": follower_id, "followed_id": followed_id}
        )

    def followed_ids(self, follower_id):
        items, start = [], {}
        while True:
            page = self.table.query(
                KeyConditionExpression=Key("follower_id").eq(follower_id), **start
            )
            items.extend(page["Items"])
            if "LastEvaluatedKey" not in page:
                break
            start = {"ExclusiveStartKey": page["LastEvaluatedKey"]}
        items.sort(key=lambda item: (item["created_at"], item["followed_id"]))
        return [int(item["followed_id"]) for item in items]


def from_config(config):
    if config.get("FEED_TABLE"):
        return DynamoFollows(config["FEED_TABLE"])
    return Follows(config["DB_PATH"])
