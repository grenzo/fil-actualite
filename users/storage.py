"""Accès aux comptes : SQLite en local, DynamoDB sur AWS, avec la même interface."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr

# Une recherche lit au plus 5 pages DynamoDB (1 Mo chacune), même sans résultat.
MAX_SCAN_PAGES = 5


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


class DynamoUsers:
    """Table unique à clé pk : profils, réservations de nom et d'e-mail, compteur d'identifiants.

    - pk = "user#<id>"        : le profil complet
    - pk = "username#<nom>"   : réserve un nom (en minuscules) pour garantir l'unicité
    - pk = "email#<adresse>"  : réserve une adresse
    - pk = "counter"          : dernier identifiant attribué
    """

    def __init__(self, table_name, resource=None):
        self.resource = resource or boto3.resource("dynamodb")
        self.table = self.resource.Table(table_name)

    def init_db(self):
        pass

    @staticmethod
    def _user(item):
        if not item:
            return None
        user = {
            key: item[key]
            for key in ("username", "email", "password_hash", "created_at")
        }
        user["id"] = int(item["id"])
        return user

    def create(self, username, email, password_hash):
        user_id = int(
            self.table.update_item(
                Key={"pk": "counter"},
                UpdateExpression="ADD next_id :one",
                ExpressionAttributeValues={":one": 1},
                ReturnValues="UPDATED_NEW",
            )["Attributes"]["next_id"]
        )
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        name = self.table.name
        absent = "attribute_not_exists(pk)"
        try:
            self.resource.meta.client.transact_write_items(
                TransactItems=[
                    {
                        "Put": {
                            "TableName": name,
                            "ConditionExpression": absent,
                            "Item": item,
                        }
                    }
                    for item in (
                        {"pk": f"username#{username.lower()}", "id": user_id},
                        {"pk": f"email#{email.lower()}", "id": user_id},
                        {
                            "pk": f"user#{user_id}",
                            "id": user_id,
                            "username": username,
                            "username_lower": username.lower(),
                            "email": email,
                            "password_hash": password_hash,
                            "created_at": now,
                        },
                    )
                ]
            )
        except (
            self.resource.meta.client.exceptions.TransactionCanceledException
        ) as error:
            raise DuplicateUser from error
        return self.by_id(user_id)

    def by_id(self, user_id):
        return self._user(
            self.table.get_item(Key={"pk": f"user#{user_id}"}).get("Item")
        )

    def by_login(self, login):
        for prefix in ("username", "email"):
            item = self.table.get_item(Key={"pk": f"{prefix}#{login.lower()}"}).get(
                "Item"
            )
            if item:
                return self.by_id(int(item["id"]))
        return None

    def by_ids(self, ids):
        keys = [{"pk": f"user#{user_id}"} for user_id in ids]
        items = []
        while keys:
            response = self.resource.batch_get_item(
                RequestItems={self.table.name: {"Keys": keys}}
            )
            items.extend(response["Responses"].get(self.table.name, []))
            keys = (
                response.get("UnprocessedKeys", {})
                .get(self.table.name, {})
                .get("Keys", [])
            )
        return sorted(map(self._user, items), key=lambda user: user["username"].lower())

    def search(self, query):
        # Pas d'index plein texte dans DynamoDB : Scan filtré, borné à 50 résultats,
        # sans lire les e-mails ni les hachages de mots de passe.
        options = {
            "FilterExpression": Attr("pk").begins_with("user#")
            & Attr("username_lower").contains(query.lower()),
            "ProjectionExpression": "id, username, created_at",
        }
        users = []
        for _ in range(MAX_SCAN_PAGES):
            if len(users) >= 50:
                break
            page = self.table.scan(**options)
            users.extend(
                {
                    "id": int(item["id"]),
                    "username": item["username"],
                    "created_at": item["created_at"],
                }
                for item in page["Items"]
            )
            if "LastEvaluatedKey" not in page:
                break
            options["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return sorted(users, key=lambda user: user["username"].lower())[:50]

    def change_password(self, user_id, old_hash, new_hash):
        try:
            self.table.update_item(
                Key={"pk": f"user#{user_id}"},
                UpdateExpression="SET password_hash = :new",
                ConditionExpression="password_hash = :old",
                ExpressionAttributeValues={":new": new_hash, ":old": old_hash},
            )
        except self.resource.meta.client.exceptions.ConditionalCheckFailedException:
            return False
        return True


def from_config(config):
    if config.get("USERS_TABLE"):
        return DynamoUsers(config["USERS_TABLE"])
    return Users(config["DB_PATH"])
