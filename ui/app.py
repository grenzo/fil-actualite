# Squelette commun : remplacer par le vrai service en gardant /health.
from flask import Flask, jsonify

app = Flask(__name__)


@app.get("/health")
def health():
    return jsonify(status="ok")
