"""Créer la configuration locale sans afficher les secrets ni écraser un fichier existant."""

import secrets
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    values = {
        "JWT_SECRET": secrets.token_hex(32),
        "UI_SECRET_KEY": secrets.token_hex(32),
        "USERS_URL": "http://users:5000",
        "POSTS_URL": "http://posts:5000",
        "FEED_URL": "http://feed:5000",
        "SERVICE_TIMEOUT": "5",
        "COOKIE_SECURE": "false",
    }
    try:
        with (root / ".env").open("x", encoding="utf-8", newline="\n") as output:
            output.write("".join(f"{key}={value}\n" for key, value in values.items()))
    except FileExistsError:
        raise SystemExit(
            ".env existe déjà : sa configuration a été conservée."
        ) from None
    print("Configuration locale créée dans .env.")


if __name__ == "__main__":
    main()
