from flask import Flask, jsonify, request, g, send_file
import storage
import images
from auth import require_auth
from werkzeug.exceptions import HTTPException

app = Flask(__name__)
MAX_CONTENT_LENGTH = 5000
DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_AUTHOR_ID = 2**63 - 1

app.config["MAX_CONTENT_LENGTH"] = images.MAX_IMAGE_SIZE + 64 * 1024


def serialize_post(post):
    post = dict(post)
    return {
        "id": post["id"],
        "author_id": post["author_id"],
        "content": post["content"],
        "has_image": bool(post.get("image_key")),
        "created_at": post["created_at"],
    }
storage.init_db()

@app.get("/health")
def health():
    return jsonify(status="ok")

@app.post("/posts")
@require_auth
def create_post():
    if request.mimetype != "multipart/form-data":
        return jsonify(error="Le format multipart/form-data est obligatoire."), 400

    content = request.form.get("content")
    image_file = request.files.get("photo")
    if not isinstance(content, str):
        return jsonify(error="Le contenu doit être une chaîne de caractères."), 400
        
    content = content.strip()
    if not content:
        return jsonify(error="Le contenu ne peut pas être vide."), 400
    if len(content) > MAX_CONTENT_LENGTH:
        return jsonify(error=f"Le contenu ne peut pas dépasser {MAX_CONTENT_LENGTH} caractères."), 400

    image_key = None
    if image_file and image_file.filename:
        try:
            image_key = images.save_image(image_file)
        except ValueError as error:
            return jsonify(error=str(error)), 400
    try:
        post = storage.create_post(author_id=g.user_id, content=content, image_key=image_key,)
    except Exception:
        app.logger.exception("Erreur lors de la création de la publication.")
        if image_key:
            try:
                images.delete_image(image_key)
            except Exception:
                app.logger.exception("Erreur lors de la suppression de l'image.")
        return jsonify(error="Impossible de créer la publication."), 500
    return jsonify(post=serialize_post(post)), 201


@app.get("/posts")
@require_auth

def list_posts():
    authors_param = request.args.get("authors")
    if not authors_param:
        return jsonify(error="Le paramètre authors est obligatoire."), 400
    raw_author_ids = authors_param.split(",")
    if not 1 <= len(raw_author_ids) <= 100:
        return jsonify(error="Liste d'auteurs invalide."), 400
    if any(not author_id.isascii() or not author_id.isdecimal() or len(author_id) > 19 for author_id in raw_author_ids):
        return jsonify(error="Identifiants d'auteurs invalides."), 400
    author_ids = [int(author_id) for author_id in raw_author_ids]
    if any(not 1 <= author_id <= MAX_AUTHOR_ID for author_id in author_ids):
        return jsonify(error="Liste d'auteurs invalide."), 400
    author_ids = list(dict.fromkeys(author_ids))

    limit_param = request.args.get("limit", str(DEFAULT_LIMIT))
    if not limit_param.isascii() or not limit_param.isdecimal():
        return jsonify(error="La limite doit être un entier."), 400
    normalized_limit = limit_param.lstrip("0") or "0"
    if len(normalized_limit) > 3:
        return jsonify(error=f"La limite doit être comprise entre 1 et {MAX_LIMIT}."), 400
    limit = int(normalized_limit)
    if not 1 <= limit <= MAX_LIMIT:
        return jsonify(error=f"La limite doit être comprise entre 1 et {MAX_LIMIT}."), 400

    posts = storage.list_posts(author_ids, limit)
    serialized_posts = [serialize_post(post) for post in posts]
    return jsonify(posts=serialized_posts), 200


@app.get("/posts/<int:post_id>/image")
@require_auth
def get_post_image(post_id):
    post = storage.get_post(post_id)
    if post is None or not post["image_key"]:
        return jsonify(error="Image introuvable."), 404

    image_key = post["image_key"]
    image_path = images.get_image_path(image_key)
    mimetype = images.get_image_mimetype(image_key)
    if image_path is None or mimetype is None:
        return jsonify(error="Image introuvable."), 404

    response = send_file(image_path, mimetype=mimetype, as_attachment=False, download_name=image_key, conditional=True,)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(413)
def request_too_large(error):
    return jsonify(error="La requête dépasse la taille maximale autorisée."), 413

@app.errorhandler(HTTPException)
def handle_http_exception(error):
    return jsonify(error=error.description), error.code

@app.errorhandler(Exception)
def handle_unexpected_exception(error):
    app.logger.exception("Erreur inattendue dans l'API Posts.")
    return jsonify(error="Une erreur interne est survenue."), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

