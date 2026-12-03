"""Accès aux données de Feed. Seul fichier à modifier pour passer à DynamoDB."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

DB_PATH = os.environ.get("DB_PATH", "feed.db")


@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    with _db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS follows (
                follower_id INTEGER NOT NULL,
                followed_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (follower_id, followed_id)
            )"""
        )


def follow(follower_id, followed_id):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO follows VALUES (?, ?, ?)",
            (follower_id, followed_id, now),
        )


def unfollow(follower_id, followed_id):
    with _db() as conn:
        conn.execute(
            "DELETE FROM follows WHERE follower_id = ? AND followed_id = ?",
            (follower_id, followed_id),
        )


def followed_ids(follower_id):
    with _db() as conn:
        rows = conn.execute(
            "SELECT followed_id FROM follows WHERE follower_id = ? ORDER BY created_at",
            (follower_id,),
        ).fetchall()
    return [row[0] for row in rows]
