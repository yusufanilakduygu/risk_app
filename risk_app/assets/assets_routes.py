# -*- coding: utf-8 -*-
import math

import oracledb
from flask import redirect, render_template, request, url_for

from .. import risk_bp
from ..risk_config import (
    RISK_DB_HOST,
    RISK_DB_PASSWORD,
    RISK_DB_PORT,
    RISK_DB_SERVICE_NAME,
    RISK_DB_USER,
    RISK_DESCRIPTION_PAGE_SIZE,
)


ASSET_TYPES = ("Oracle", "MS SQL Server")
RISK_IMPACTS = (1, 2, 3, 4, 5)


def assets_get_connection():
    dsn = oracledb.makedsn(
        RISK_DB_HOST,
        RISK_DB_PORT,
        service_name=RISK_DB_SERVICE_NAME,
    )
    return oracledb.connect(
        user=RISK_DB_USER,
        password=RISK_DB_PASSWORD,
        dsn=dsn,
    )


def assets_search_clause(search_text):
    if not search_text:
        return "", {}

    return (
        """
        WHERE LOWER(TO_CHAR(ASSET_ID)) LIKE :search
           OR LOWER(ASSET_NAME) LIKE :search
           OR LOWER(DATASOURCE_NAME) LIKE :search
           OR LOWER(TO_CHAR(RISK_IMPACT)) LIKE :search
           OR LOWER(TYPE) LIKE :search
           OR LOWER(NOTES) LIKE :search
        """,
        {"search": f"%{search_text.lower()}%"},
    )


def assets_fetch_list(search_text, page):
    where_clause, params = assets_search_clause(search_text)
    offset = (page - 1) * RISK_DESCRIPTION_PAGE_SIZE

    count_sql = f"""
        SELECT COUNT(*)
        FROM RISK.RISK_ASSETS
        {where_clause}
    """
    list_sql = f"""
        SELECT ASSET_ID, ASSET_NAME, DATASOURCE_NAME, RISK_IMPACT, TYPE, NOTES
        FROM RISK.RISK_ASSETS
        {where_clause}
        ORDER BY ASSET_ID DESC
        OFFSET :offset ROWS FETCH NEXT :page_size ROWS ONLY
    """

    with assets_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(count_sql, params)
            total_records = cursor.fetchone()[0]

            list_params = {
                **params,
                "offset": offset,
                "page_size": RISK_DESCRIPTION_PAGE_SIZE,
            }
            cursor.execute(list_sql, list_params)
            rows = [
                {
                    "asset_id": row[0],
                    "asset_name": row[1],
                    "datasource_name": row[2],
                    "risk_impact": row[3],
                    "type": row[4],
                    "notes": row[5],
                }
                for row in cursor.fetchall()
            ]

    return total_records, rows


def assets_fetch_one(asset_id):
    sql = """
        SELECT ASSET_ID, ASSET_NAME, DATASOURCE_NAME, RISK_IMPACT, TYPE, NOTES
        FROM RISK.RISK_ASSETS
        WHERE ASSET_ID = :asset_id
    """

    with assets_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"asset_id": asset_id})
            row = cursor.fetchone()

    if not row:
        return None

    return {
        "asset_id": row[0],
        "asset_name": row[1],
        "datasource_name": row[2],
        "risk_impact": row[3],
        "type": row[4],
        "notes": row[5],
    }


def assets_form_data():
    risk_impact_raw = request.form.get("risk_impact", "").strip()
    risk_impact = None
    if risk_impact_raw:
        try:
            risk_impact = int(risk_impact_raw)
        except ValueError:
            risk_impact = None

    return {
        "asset_name": request.form.get("asset_name", "").strip(),
        "datasource_name": request.form.get("datasource_name", "").strip(),
        "risk_impact": risk_impact,
        "type": request.form.get("type", "").strip(),
        "notes": request.form.get("notes", "").strip(),
    }


def assets_validate(data):
    errors = []

    if not data["asset_name"]:
        errors.append("Asset Name is required.")
    if not data["datasource_name"]:
        errors.append("Datasource Name is required.")
    if data["risk_impact"] not in RISK_IMPACTS:
        errors.append("Risk Impact must be between 1 and 5.")
    if data["type"] not in ASSET_TYPES:
        errors.append("Type must be Oracle or MS SQL Server.")

    return errors


@risk_bp.route("/assets")
def assets_list():
    search_text = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    if page < 1:
        page = 1

    error = None
    delete_error = request.args.get("delete_error", "").strip()
    rows = []
    total_records = 0

    try:
        total_records, rows = assets_fetch_list(search_text, page)
    except oracledb.Error as exc:
        error = str(exc)

    total_pages = max(1, math.ceil(total_records / RISK_DESCRIPTION_PAGE_SIZE))
    if page > total_pages:
        return redirect(url_for("risk_bp.assets_list", q=search_text, page=total_pages))

    start_record = 0
    end_record = 0
    if total_records:
        start_record = ((page - 1) * RISK_DESCRIPTION_PAGE_SIZE) + 1
        end_record = min(page * RISK_DESCRIPTION_PAGE_SIZE, total_records)

    if delete_error:
        error = delete_error

    return render_template(
        "assets/assets_list.html",
        rows=rows,
        search_text=search_text,
        page=page,
        page_size=RISK_DESCRIPTION_PAGE_SIZE,
        total_pages=total_pages,
        total_records=total_records,
        start_record=start_record,
        end_record=end_record,
        error=error,
    )


@risk_bp.route("/assets/new", methods=["GET", "POST"])
def assets_new():
    asset = {
        "asset_id": None,
        "asset_name": "",
        "datasource_name": "",
        "risk_impact": "",
        "type": "",
        "notes": "",
    }
    errors = []

    if request.method == "POST":
        asset = assets_form_data()
        errors = assets_validate(asset)

        if not errors:
            sql = """
                INSERT INTO RISK.RISK_ASSETS
                    (ASSET_NAME, DATASOURCE_NAME, RISK_IMPACT, TYPE, NOTES)
                VALUES
                    (:asset_name, :datasource_name, :risk_impact, :type, :notes)
            """
            try:
                with assets_get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(sql, asset)
                    connection.commit()
                return redirect(url_for("risk_bp.assets_list"))
            except oracledb.Error as exc:
                errors.append(str(exc))

    return render_template(
        "assets/assets_form.html",
        asset=asset,
        errors=errors,
        form_title="New Asset",
        action_url=url_for("risk_bp.assets_new"),
        asset_types=ASSET_TYPES,
        risk_impacts=RISK_IMPACTS,
    )


@risk_bp.route("/assets/<int:asset_id>/edit", methods=["GET", "POST"])
def assets_edit(asset_id):
    asset = assets_fetch_one(asset_id)
    if not asset:
        return redirect(url_for("risk_bp.assets_list"))

    errors = []
    if request.method == "POST":
        asset = {
            "asset_id": asset_id,
            **assets_form_data(),
        }
        errors = assets_validate(asset)

        if not errors:
            sql = """
                UPDATE RISK.RISK_ASSETS
                SET ASSET_NAME = :asset_name,
                    DATASOURCE_NAME = :datasource_name,
                    RISK_IMPACT = :risk_impact,
                    TYPE = :type,
                    NOTES = :notes
                WHERE ASSET_ID = :asset_id
            """
            try:
                with assets_get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(sql, asset)
                    connection.commit()
                return redirect(url_for("risk_bp.assets_list"))
            except oracledb.Error as exc:
                errors.append(str(exc))

    return render_template(
        "assets/assets_form.html",
        asset=asset,
        errors=errors,
        form_title="Edit Asset",
        action_url=url_for("risk_bp.assets_edit", asset_id=asset_id),
        asset_types=ASSET_TYPES,
        risk_impacts=RISK_IMPACTS,
    )


@risk_bp.route("/assets/<int:asset_id>/delete", methods=["POST"])
def assets_delete(asset_id):
    sql = """
        DELETE FROM RISK.RISK_ASSETS
        WHERE ASSET_ID = :asset_id
    """

    try:
        with assets_get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, {"asset_id": asset_id})
            connection.commit()
    except oracledb.Error as exc:
        return redirect(
            url_for(
                "risk_bp.assets_list",
                q=request.form.get("q", "").strip(),
                page=request.form.get("page", 1),
                delete_error=str(exc),
            )
        )

    return redirect(
        url_for(
            "risk_bp.assets_list",
            q=request.form.get("q", "").strip(),
            page=request.form.get("page", 1),
        )
    )
