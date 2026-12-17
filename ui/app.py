"""Pages Flask et passerelle unique du navigateur vers les API métier."""

import os
from datetime import datetime
from functools import wraps

import jwt
from flask import (
    Flask,
    Response,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from .auth import decode_token, get_jwt_secret
from .clients import (
    IMAGE_TYPES,
    MAX_IMAGE_SIZE,
    ServiceError,
    Services,
    collection,
    identifier,
)


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            flash("Connecte-toi pour continuer.", "info")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def create_app(config=None):
    app = Flask(__name__)
    secure = os.environ.get("COOKIE_SECURE", "false").lower() == "true"
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("UI_SECRET_KEY"),
        JWT_SECRET=os.environ.get("JWT_SECRET"),
        USERS_URL=os.environ.get("USERS_URL", "http://users:5000"),
        POSTS_URL=os.environ.get("POSTS_URL", "http://posts:5000"),
        FEED_URL=os.environ.get("FEED_URL", "http://feed:5000"),
        SERVICE_TIMEOUT=os.environ.get("SERVICE_TIMEOUT", "5"),
        SESSION_COOKIE_NAME="ui_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=secure,
        MAX_CONTENT_LENGTH=6 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=64 * 1024,
    )
    app.config.update(config or {})
    secret = app.config["SECRET_KEY"]
    if not isinstance(secret, str) or len(secret.encode("utf-8")) < 32:
        raise RuntimeError("UI_SECRET_KEY doit contenir au moins 32 octets aléatoires.")
    with app.app_context():
        if secret == get_jwt_secret():
            raise RuntimeError("UI_SECRET_KEY et JWT_SECRET doivent être différents.")
    api = Services(
        {
            name: app.config[name.upper() + "_URL"]
            for name in ("users", "posts", "feed")
        },
        app.config["SERVICE_TIMEOUT"],
    )
    app.extensions["services"] = api
    CSRFProtect(app)

    @app.before_request
    def load_user():
        g.user = None
        g.token = request.cookies.get("access_token")
        g.clear_token = False
        if g.token:
            try:
                claims = decode_token(g.token)
                g.user = {"id": int(claims["sub"]), "username": claims["username"]}
            except jwt.InvalidTokenError:
                g.token = None
                g.clear_token = True

    def clear_login(response):
        response.delete_cookie(
            "access_token",
            path="/",
            httponly=True,
            samesite="Lax",
            secure=app.config["SESSION_COOKIE_SECURE"],
        )
        return response

    @app.after_request
    def response_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self'; style-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if getattr(g, "clear_token", False):
            clear_login(response)
        return response

    @app.errorhandler(CSRFError)
    def csrf_error(error):
        return render_template(
            "error.html",
            title="Formulaire expiré",
            message="Recharge la page avant de renvoyer le formulaire.",
        ), 400

    @app.errorhandler(ServiceError)
    def service_error(error):
        if error.status == 401:
            session.clear()
            flash("Ta session a expiré. Connecte-toi à nouveau.", "info")
            return clear_login(redirect(url_for("login")))
        return render_template(
            "error.html", title="La demande n'a pas abouti", message=error.message
        ), error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        message = (
            "Le fichier envoyé est trop volumineux (5 Mo maximum par photo)."
            if error.code == 413
            else error.description
        )
        return render_template(
            "error.html", title=f"Erreur {error.code}", message=message
        ), error.code

    @app.template_filter("date_fr")
    def date_fr(value):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime(
                "%d/%m/%Y à %H:%M UTC"
            )
        except (ValueError, AttributeError):
            return "Date inconnue"

    def user_list(ids):
        users = {}
        ids = list(dict.fromkeys(ids))
        for offset in range(0, len(ids), 100):
            data = api.json(
                "users",
                "GET",
                "/users",
                g.token,
                params={"ids": ",".join(map(str, ids[offset : offset + 100]))},
            )
            for user in collection(data, "users"):
                if (
                    not isinstance(user, dict)
                    or not identifier(user.get("id"))
                    or not isinstance(user.get("username"), str)
                ):
                    raise ServiceError("Les profils reçus sont incomplets.")
                users[user["id"]] = user
        return users

    def posts_with_authors(data):
        posts = collection(data, "posts")
        for post in posts:
            if (
                not isinstance(post, dict)
                or not identifier(post.get("id"))
                or not identifier(post.get("author_id"))
                or not isinstance(post.get("content"), str)
                or not isinstance(post.get("created_at"), str)
            ):
                raise ServiceError("Les publications reçues sont incomplètes.")
        names = user_list([post["author_id"] for post in posts])
        return [
            dict(
                post,
                author=names.get(
                    post["author_id"], {"username": "Compte indisponible"}
                ),
            )
            for post in posts
        ]

    def follows():
        ids = collection(api.json("feed", "GET", "/follows", g.token), "follows")
        if not all(identifier(user_id) for user_id in ids):
            raise ServiceError("La liste des abonnements reçue est incomplète.")
        return ids

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("home"))
        error = None
        status = 200
        if request.method == "POST":
            if request.form.get("password") != request.form.get(
                "password_confirmation"
            ):
                error, status = "Les deux mots de passe doivent être identiques.", 400
            else:
                try:
                    api.json(
                        "users",
                        "POST",
                        "/register",
                        json={
                            key: request.form.get(key, "")
                            for key in ("username", "email", "password")
                        },
                    )
                    flash("Ton compte est créé. Tu peux te connecter.", "success")
                    return redirect(url_for("login"), code=303)
                except ServiceError as failure:
                    error, status = failure.message, failure.status
        return render_template("register.html", error=error), status

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("home"))
        error = None
        status = 200
        if request.method == "POST":
            try:
                data = api.json(
                    "users",
                    "POST",
                    "/login",
                    json={
                        "username": request.form.get("username", ""),
                        "password": request.form.get("password", ""),
                    },
                )
                token = data.get("token")
                try:
                    claims = decode_token(token)
                except jwt.InvalidTokenError as failure:
                    raise ServiceError(
                        "La connexion n'a pas pu être établie."
                    ) from failure
                session.clear()
                response = redirect(url_for("home"), code=303)
                response.set_cookie(
                    "access_token",
                    token,
                    max_age=max(0, int(claims["exp"] - datetime.now().timestamp())),
                    httponly=True,
                    samesite="Lax",
                    secure=app.config["SESSION_COOKIE_SECURE"],
                    path="/",
                )
                return response
            except ServiceError as failure:
                error, status = failure.message, failure.status
        return render_template("login.html", error=error), status

    @app.post("/logout")
    def logout():
        session.clear()
        flash("Tu es déconnecté.", "success")
        return clear_login(redirect(url_for("login"), code=303))

    @app.route("/account/password", methods=["GET", "POST"])
    @login_required
    def password():
        error = None
        status = 200
        if request.method == "POST":
            if request.form.get("new_password") != request.form.get(
                "password_confirmation"
            ):
                error, status = "Les deux mots de passe doivent être identiques.", 400
            else:
                try:
                    api.json(
                        "users",
                        "PUT",
                        "/me/password",
                        g.token,
                        json={
                            "old_password": request.form.get("old_password", ""),
                            "new_password": request.form.get("new_password", ""),
                        },
                    )
                    flash("Ton mot de passe a été modifié.", "success")
                    return redirect(url_for("password"), code=303)
                except ServiceError as failure:
                    error, status = failure.message, failure.status
        return render_template("password.html", error=error), status

    @app.get("/")
    @login_required
    def home():
        posts = posts_with_authors(
            api.json("feed", "GET", "/feed", g.token, params={"limit": 50})
        )
        return render_template("home.html", posts=posts)

    @app.get("/profiles/<int:user_id>")
    @login_required
    def profile(user_id):
        data = api.json("users", "GET", f"/users/{user_id}", g.token)
        user = data.get("user")
        if (
            not isinstance(user, dict)
            or user.get("id") != user_id
            or not isinstance(user.get("username"), str)
        ):
            raise ServiceError("Ce profil n'est pas disponible pour le moment.")
        posts = posts_with_authors(
            api.json(
                "posts",
                "GET",
                "/posts",
                g.token,
                params={"authors": str(user_id), "limit": 50},
            )
        )
        followed = user_id in follows() if user_id != g.user["id"] else False
        return render_template(
            "profile.html", profile=user, posts=posts, followed=followed
        )

    @app.get("/search")
    @login_required
    def search():
        query = request.args.get("q", "").strip()
        users = []
        if query:
            users = collection(
                api.json("users", "GET", "/users", g.token, params={"search": query}),
                "users",
            )
            if any(
                not isinstance(user, dict)
                or not identifier(user.get("id"))
                or not isinstance(user.get("username"), str)
                for user in users
            ):
                raise ServiceError("Les profils reçus sont incomplets.")
        posts = (
            posts_with_authors(
                api.json(
                    "posts",
                    "GET",
                    "/posts/search",
                    g.token,
                    params={"q": query, "limit": 20},
                )
            )
            if query
            else []
        )
        return render_template("search.html", users=users, posts=posts, query=query)

    @app.get("/following")
    @login_required
    def following():
        users = list(user_list(follows()).values())
        return render_template(
            "people.html", title="Mes abonnements", users=users, searching=False
        )

    @app.post("/profiles/<int:user_id>/follow")
    @login_required
    def follow(user_id):
        api.json("users", "GET", f"/users/{user_id}", g.token)
        api.json("feed", "PUT", f"/follows/{user_id}", g.token)
        flash("Cet abonnement a été ajouté.", "success")
        return redirect(url_for("profile", user_id=user_id), code=303)

    @app.post("/profiles/<int:user_id>/unfollow")
    @login_required
    def unfollow(user_id):
        api.json("feed", "DELETE", f"/follows/{user_id}", g.token)
        flash("Cet abonnement a été retiré.", "success")
        return redirect(url_for("profile", user_id=user_id), code=303)

    @app.route("/publish", methods=["GET", "POST"])
    @login_required
    def publish():
        error = None
        status = 200
        if request.method == "POST":
            content = request.form.get("content", "").strip()
            photo = request.files.get("photo")
            try:
                if not 1 <= len(content) <= 5000:
                    raise ServiceError("Écris un texte de 1 à 5 000 caractères.", 400)
                files = {"content": (None, content)}
                if photo and photo.filename:
                    photo.stream.seek(0, 2)
                    size = photo.stream.tell()
                    photo.stream.seek(0)
                    if (
                        not 0 < size <= MAX_IMAGE_SIZE
                        or photo.mimetype not in IMAGE_TYPES
                    ):
                        raise ServiceError(
                            "Choisis une photo JPEG, PNG ou WebP de 5 Mo maximum.", 400
                        )
                    files["photo"] = (
                        secure_filename(photo.filename) or "photo",
                        photo.stream,
                        photo.mimetype,
                    )
                api.json(
                    "posts",
                    "POST",
                    "/posts",
                    g.token,
                    files=files,
                )
                flash("Ta publication est en ligne.", "success")
                return redirect(url_for("profile", user_id=g.user["id"]), code=303)
            except ServiceError as failure:
                error, status = failure.message, failure.status
        return render_template("publish.html", error=error), status

    @app.get("/posts/<int:post_id>/image")
    @login_required
    def image(post_id):
        data, mimetype = api.image(post_id, g.token)
        response = Response(data, mimetype=mimetype)
        response.headers["Content-Disposition"] = (
            f'inline; filename="photo-{post_id}.{IMAGE_TYPES[mimetype]}"'
        )
        return response

    return app
