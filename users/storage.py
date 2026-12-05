"""Accès SQLite de Users, isolés des routes pour préparer le passage à DynamoDB."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class DuplicateUser(Exception):
    """Le nom ou l'adresse e-mail existe déjà."""


class Users:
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
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)

    def create(self, username, email, password_hash):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            with self.connection() as connection:
                cursor = connection.execute(
                    "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (username, email, password_hash, now),
                )
                user_id = cursor.lastrowid
        except sqlite3.IntegrityError as error:
            raise DuplicateUser from error
        return self.by_id(user_id)

    def by_id(self, user_id):
        with self.connection() as connection:
            return connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()

    def by_login(self, login):
        with self.connection() as connection:
            return connection.execute(
                "SELECT * FROM users WHERE username = ? OR email = ?",
                (login, login),
            ).fetchone()

    def by_ids(self, ids):
        placeholders = ",".join("?" for _ in ids)
        with self.connection() as connection:
            return connection.execute(
                f"SELECT * FROM users WHERE id IN ({placeholders}) ORDER BY username COLLATE NOCASE",
                ids,
            ).fetchall()

    def search(self, query):
        literal = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with self.connection() as connection:
            return connection.execute(
                "SELECT * FROM users WHERE username LIKE ? ESCAPE '\\' ORDER BY username COLLATE NOCASE LIMIT 50",
                (f"%{literal}%",),
            ).fetchall()

    def change_password(self, user_id, old_hash, new_hash):
        with self.connection() as connection:
            result = connection.execute(
                "UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?",
                (new_hash, user_id, old_hash),
            )
            return result.rowcount == 1
