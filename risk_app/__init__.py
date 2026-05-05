# -*- coding: utf-8 -*-
from flask import Blueprint

risk_bp = Blueprint(
    "risk_bp",
    __name__,
    template_folder="templates",
    static_folder="static"
)

from .risk_routes import *
from .descriptions.descriptions_routes import *
from .assets.assets_routes import *
from .exec_risk.exec_risk_routes import *
from .executions.executions_routes import *
from .assessments.assessments_routes import *
from .reports.reports_routes import *
