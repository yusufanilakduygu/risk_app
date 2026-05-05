# -*- coding: utf-8 -*-
from flask import Flask

app = Flask(__name__)

from risk_app import risk_bp

app.register_blueprint(risk_bp, url_prefix="/risk")

@app.route("/")
def home():
    return "", 204   # boş sayfa

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)