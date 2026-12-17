
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

DB_PATH = os.environ.get("DB_PATH", "posts.db")

@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()

def init_db():
    with _db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                author_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                image_key TEXT,
                created_at TEXT NOT NULL
            )"""
        )

        conn.execute(
            """CREATE INDEX IF NOT EXISTS idx_posts_author_created
               ON posts (author_id, created_at DESC, id DESC)"""
        )


def create_post(author_id, content, image_key=None):
    created_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with _db() as conn:
        cursor = conn.execute(
            """INSERT INTO posts (author_id, content, image_key, created_at)
            VALUES (?, ?, ?, ?)""",
            (author_id, content, image_key, created_at),
        )
        post_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,),).fetchone()
        if row is None:
            raise RuntimeError("La publication créée est introuvable.")
        post = dict(row)
    return post

def get_post(post_id):
    with _db() as conn:
        row = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,),).fetchone()
    return dict(row) if row else None

def list_posts(author_ids, limit=50):
    if not author_ids:
        return []

    placeholders = ",".join("?" for _ in author_ids)
    with _db() as conn:
        rows = conn.execute(
            f"""SELECT * FROM posts
                WHERE author_id IN ({placeholders})
                ORDER BY created_at DESC, id DESC
                LIMIT ?""",
            (*author_ids, limit),
        ).fetchall()

    return [dict(row) for row in rows]