"""Parcours HTTP de bout en bout avec les quatre vrais services."""

import base64
import io
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "un mot de passe de parcours"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZusAAAAASUVORK5CYII="
)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    work = tmp_path_factory.mktemp("journey")
    ports = {name: free_port() for name in ("users", "posts", "feed", "ui")}
    env = dict(
        os.environ,
        JWT_SECRET=secrets.token_hex(32),
        UI_SECRET_KEY=secrets.token_hex(32),
        COOKIE_SECURE="false",
        PYTHONUNBUFFERED="1",
    )
    env.update(
        {
            name.upper() + "_URL": f"http://127.0.0.1:{port}"
            for name, port in ports.items()
        }
    )
    targets = {
        name: (ROOT, f"{name}.app:create_app", True)
        for name in ("users", "posts", "feed", "ui")
    }
    processes = []
    logs = []
    probe = requests.Session()
    probe.trust_env = False
    try:
        for name, (directory, target, factory) in targets.items():
            log = (work / f"{name}.log").open("w+", encoding="utf-8")
            logs.append(log)
            command = [
                sys.executable,
                "-m",
                "waitress",
                f"--listen=127.0.0.1:{ports[name]}",
            ]
            if factory:
                command.append("--call")
            command.append(target)
            process = subprocess.Popen(
                command,
                cwd=directory,
                env=dict(
                    env,
                    DB_PATH=str(work / f"{name}.db"),
                    PHOTOS_DIR=str(work / "photos"),
                ),
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            processes.append(process)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    if (
                        probe.get(
                            f"http://127.0.0.1:{ports[name]}/health", timeout=1
                        ).status_code
                        == 200
                    ):
                        break
                except requests.RequestException:
                    pass
                if process.poll() is not None:
                    log.seek(0)
                    pytest.fail(f"Le service {name} s'est arrêté : {log.read()}")
                time.sleep(0.1)
            else:
                pytest.fail(f"Le service {name} n'a pas démarré à temps.")
        yield f"http://127.0.0.1:{ports['ui']}"
    finally:
        probe.close()
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        for log in logs:
            log.close()


def submit(browser, base, path, data, files=None, action=None):
    response = browser.get(base + path, timeout=8)
    assert response.status_code == 200, response.text
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.text
    return browser.post(
        base + (action or path),
        data=dict(data, csrf_token=match.group(1)),
        files=files,
        timeout=8,
        allow_redirects=False,
    )


def account(browser, base, username):
    assert (
        submit(
            browser,
            base,
            "/register",
            {
                "username": username,
                "email": f"{username}@example.test",
                "password": PASSWORD,
                "password_confirmation": PASSWORD,
            },
        ).status_code
        == 303
    )
    assert (
        submit(
            browser, base, "/login", {"username": username, "password": PASSWORD}
        ).status_code
        == 303
    )


def test_full_browser_journey_through_ui_only(stack):
    with requests.Session() as alex, requests.Session() as felipe:
        alex.trust_env = felipe.trust_env = False
        account(alex, stack, "alex")
        assert "Votre fil prend vie" in alex.get(stack + "/", timeout=8).text
        account(felipe, stack, "felipe")
        assert (
            submit(
                felipe,
                stack,
                "/publish",
                {"content": "Première nouvelle du projet"},
                files={"photo": ("photo.png", io.BytesIO(PNG), "image/png")},
            ).status_code
            == 303
        )
        assert (
            submit(
                felipe, stack, "/publish", {"content": "Une deuxième nouvelle"}
            ).status_code
            == 303
        )
        search = alex.get(stack + "/search", params={"q": "felipe"}, timeout=8)
        assert search.status_code == 200 and "felipe" in search.text
        words = alex.get(stack + "/search", params={"q": "DEUXIÈME"}, timeout=8)
        assert words.status_code == 200 and "Une deuxième nouvelle" in words.text
        assert (
            submit(
                alex, stack, "/profiles/2", {}, action="/profiles/2/follow"
            ).status_code
            == 303
        )
        feed = alex.get(stack + "/", timeout=8)
        assert feed.status_code == 200
        assert feed.text.index("Une deuxième nouvelle") < feed.text.index(
            "Première nouvelle du projet"
        )
        assert 'src="/posts/1/image"' in feed.text
        assert "http://posts" not in feed.text and "http://users" not in feed.text
        assert alex.cookies.get("access_token") not in feed.text
        photo = alex.get(stack + "/posts/1/image", timeout=8)
        assert photo.status_code == 200 and photo.content == PNG
        assert photo.headers["Content-Type"] == "image/png"
        following = alex.get(stack + "/following", timeout=8)
        assert following.status_code == 200 and "felipe" in following.text
        assert (
            submit(
                alex, stack, "/profiles/2", {}, action="/profiles/2/unfollow"
            ).status_code
            == 303
        )
        assert (
            "Première nouvelle du projet" not in alex.get(stack + "/", timeout=8).text
        )
        new_password = "une autre phrase pour demain"
        assert (
            submit(
                alex,
                stack,
                "/account/password",
                {
                    "old_password": PASSWORD,
                    "new_password": new_password,
                    "password_confirmation": new_password,
                },
            ).status_code
            == 303
        )
        assert (
            submit(alex, stack, "/account/password", {}, action="/logout").status_code
            == 303
        )
        assert alex.cookies.get("access_token") is None
        assert (
            alex.get(stack + "/", timeout=8, allow_redirects=False).status_code == 302
        )
        assert (
            submit(
                alex, stack, "/login", {"username": "alex", "password": PASSWORD}
            ).status_code
            == 401
        )
        assert (
            submit(
                alex, stack, "/login", {"username": "alex", "password": new_password}
            ).status_code
            == 303
        )


def test_auth_copies_are_identical():
    source = (ROOT / "users" / "auth.py").read_bytes()
    assert all(
        (ROOT / name / "auth.py").read_bytes() == source
        for name in ("ui", "posts", "feed")
    )
