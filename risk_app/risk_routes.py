# -*- coding: utf-8 -*-
from flask import render_template

from . import risk_bp

@risk_bp.route("/")
def risk_home():
    return render_template("risk_home.html")
