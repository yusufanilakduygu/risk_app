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


def description_get_connection():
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


def description_search_clause(search_text):
    if not search_text:
        return "", {}

    return (
        """
        WHERE LOWER(TO_CHAR(RISK_ID)) LIKE :search
           OR LOWER(RISK_NAME) LIKE :search
           OR LOWER(ASSESSMENT_DESCRIPTION) LIKE :search
           OR LOWER(NOTES) LIKE :search
        """,
        {"search": f"%{search_text.lower()}%"},
    )


def description_fetch_list(search_text, page):
    where_clause, params = description_search_clause(search_text)
    offset = (page - 1) * RISK_DESCRIPTION_PAGE_SIZE

    count_sql = f"""
        SELECT COUNT(*)
        FROM RISK.RISK_DESCRIPTIONS
        {where_clause}
    """
    list_sql = f"""
        SELECT RISK_ID, RISK_NAME, ASSESSMENT_DESCRIPTION, NOTES
        FROM RISK.RISK_DESCRIPTIONS
        {where_clause}
        ORDER BY RISK_ID DESC
        OFFSET :offset ROWS FETCH NEXT :page_size ROWS ONLY
    """

    with description_get_connection() as connection:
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
                    "risk_id": row[0],
                    "risk_name": row[1],
                    "assessment_description": row[2],
                    "notes": row[3],
                }
                for row in cursor.fetchall()
            ]

    return total_records, rows


def description_fetch_one(risk_id):
    sql = """
        SELECT RISK_ID, RISK_NAME, ASSESSMENT_DESCRIPTION, NOTES
        FROM RISK.RISK_DESCRIPTIONS
        WHERE RISK_ID = :risk_id
    """

    with description_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"risk_id": risk_id})
            row = cursor.fetchone()

    if not row:
        return None

    return {
        "risk_id": row[0],
        "risk_name": row[1],
        "assessment_description": row[2],
        "notes": row[3],
    }


def description_form_data():
    return {
        "risk_name": request.form.get("risk_name", "").strip(),
        "assessment_description": request.form.get(
            "assessment_description", ""
        ).strip(),
        "notes": request.form.get("notes", "").strip(),
    }


def description_validate(data):
    errors = []

    if not data["risk_name"]:
        errors.append("Risk Name is required.")
    if not data["assessment_description"]:
        errors.append("Assessment Description is required.")

    return errors


@risk_bp.route("/description")
def description_list():
    search_text = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    if page < 1:
        page = 1

    error = None
    delete_error = request.args.get("delete_error", "").strip()
    rows = []
    total_records = 0

    try:
        total_records, rows = description_fetch_list(search_text, page)
    except oracledb.Error as exc:
        error = str(exc)

    total_pages = max(1, math.ceil(total_records / RISK_DESCRIPTION_PAGE_SIZE))
    if page > total_pages:
        return redirect(
            url_for("risk_bp.description_list", q=search_text, page=total_pages)
        )

    start_record = 0
    end_record = 0
    if total_records:
        start_record = ((page - 1) * RISK_DESCRIPTION_PAGE_SIZE) + 1
        end_record = min(page * RISK_DESCRIPTION_PAGE_SIZE, total_records)

    if delete_error:
        error = delete_error

    return render_template(
        "description/description_list.html",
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


@risk_bp.route("/description/new", methods=["GET", "POST"])
def description_new():
    description = {
        "risk_id": None,
        "risk_name": "",
        "assessment_description": "",
        "notes": "",
    }
    errors = []

    if request.method == "POST":
        description = description_form_data()
        errors = description_validate(description)

        if not errors:
            sql = """
                INSERT INTO RISK.RISK_DESCRIPTIONS
                    (RISK_NAME, ASSESSMENT_DESCRIPTION, NOTES)
                VALUES
                    (:risk_name, :assessment_description, :notes)
            """
            try:
                with description_get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(sql, description)
                    connection.commit()
                return redirect(url_for("risk_bp.description_list"))
            except oracledb.Error as exc:
                errors.append(str(exc))

    return render_template(
        "description/description_form.html",
        description=description,
        errors=errors,
        form_title="New Description",
        action_url=url_for("risk_bp.description_new"),
    )


@risk_bp.route("/description/<int:risk_id>/edit", methods=["GET", "POST"])
def description_edit(risk_id):
    description = description_fetch_one(risk_id)
    if not description:
        return redirect(url_for("risk_bp.description_list"))

    errors = []
    if request.method == "POST":
        description = {
            "risk_id": risk_id,
            **description_form_data(),
        }
        errors = description_validate(description)

        if not errors:
            sql = """
                UPDATE RISK.RISK_DESCRIPTIONS
                SET RISK_NAME = :risk_name,
                    ASSESSMENT_DESCRIPTION = :assessment_description,
                    NOTES = :notes
                WHERE RISK_ID = :risk_id
            """
            try:
                with description_get_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(sql, description)
                    connection.commit()
                return redirect(url_for("risk_bp.description_list"))
            except oracledb.Error as exc:
                errors.append(str(exc))

    return render_template(
        "description/description_form.html",
        description=description,
        errors=errors,
        form_title="Edit Description",
        action_url=url_for("risk_bp.description_edit", risk_id=risk_id),
    )


@risk_bp.route("/description/<int:risk_id>/delete", methods=["POST"])
def description_delete(risk_id):
    sql = """
        DELETE FROM RISK.RISK_DESCRIPTIONS
        WHERE RISK_ID = :risk_id
    """

    try:
        with description_get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, {"risk_id": risk_id})
            connection.commit()
    except oracledb.Error as exc:
        return redirect(
            url_for(
                "risk_bp.description_list",
                q=request.form.get("q", "").strip(),
                page=request.form.get("page", 1),
                delete_error=str(exc),
            )
        )

    return redirect(
        url_for(
            "risk_bp.description_list",
            q=request.form.get("q", "").strip(),
            page=request.form.get("page", 1),
        )
    )
