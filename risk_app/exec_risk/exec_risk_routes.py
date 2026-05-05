# -*- coding: utf-8 -*-
import io

import oracledb
from flask import Response, render_template, request

from .. import risk_bp
from ..risk_config import (
    RISK_DB_HOST,
    RISK_DB_PASSWORD,
    RISK_DB_PORT,
    RISK_DB_SERVICE_NAME,
    RISK_DB_USER,
)
from .run_risk_assessment import run_risk_assessment


def exec_risk_get_connection():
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


def exec_risk_fetch_risks():
    sql = """
        SELECT RISK_ID, RISK_NAME
        FROM RISK.RISK_DESCRIPTIONS
        ORDER BY RISK_NAME
    """

    with exec_risk_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            return [
                {
                    "risk_id": row[0],
                    "risk_name": row[1],
                }
                for row in cursor.fetchall()
            ]


def exec_risk_fetch_assessment_description(risk_id):
    sql = """
        SELECT ASSESSMENT_DESCRIPTION
        FROM RISK.RISK_DESCRIPTIONS
        WHERE RISK_ID = :risk_id
    """

    with exec_risk_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"risk_id": risk_id})
            row = cursor.fetchone()

    if not row:
        return None

    return row[0]


def exec_risk_fetch_run_dates(risk_id):
    assessment_description = exec_risk_fetch_assessment_description(risk_id)
    if not assessment_description:
        return []

    sql = """
        SELECT DISTINCT TRUNC(EXECUTION_DATE) AS RUN_DATE
        FROM BGDB.GUARDIUM_VA_DETAILS
        WHERE ASSESSMENT_DESCRIPTION = :assessment_description
        ORDER BY RUN_DATE DESC
    """

    with exec_risk_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                sql,
                {"assessment_description": assessment_description},
            )
            return [
                {
                    "value": row[0].strftime("%d-%m-%Y"),
                    "label": row[0].strftime("%d-%m-%Y"),
                }
                for row in cursor.fetchall()
                if row[0]
            ]


def exec_risk_fetch_export_rows(batch_id):
    sql = """
        SELECT
            e.BATCH_ID,
            e.RISK_ID,
            a.ASSET_NAME,
            e.PASS_PCT,
            e.RISK_SCORE,
            e.RISK_LEVEL,
            e.ASSET_ADJ_RISK_SCORE,
            e.ASSET_ADJ_RISK_LEVEL
        FROM RISK.RISK_BATCH_EXECUTIONS e
        LEFT JOIN RISK.RISK_ASSETS a
            ON a.ASSET_ID = e.ASSET_ID
        WHERE e.BATCH_ID = :batch_id
        ORDER BY a.DATASOURCE_NAME
    """

    with exec_risk_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"batch_id": batch_id})
            return cursor.fetchall()


def exec_risk_fetch_display_rows(batch_id):
    sql = """
        SELECT
            a.ASSET_NAME,
            e.PASS_PCT,
            e.RISK_SCORE,
            e.RISK_LEVEL,
            e.ASSET_ADJ_RISK_SCORE,
            e.ASSET_ADJ_RISK_LEVEL
        FROM RISK.RISK_BATCH_EXECUTIONS e
        JOIN RISK.RISK_ASSETS a
            ON a.ASSET_ID = e.ASSET_ID
        WHERE e.BATCH_ID = :batch_id
        ORDER BY a.ASSET_NAME
    """

    with exec_risk_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"batch_id": batch_id})
            return [
                {
                    "asset_name": row[0],
                    "pass_pct": row[1],
                    "risk_score": row[2],
                    "risk_level": row[3],
                    "asset_adj_risk_score": row[4],
                    "asset_adj_risk_level": row[5],
                }
                for row in cursor.fetchall()
            ]


def exec_risk_to_number(value):
    if value is None:
        return None
    return float(value)


@risk_bp.route("/exec_risk", methods=["GET", "POST"])
def exec_risk_home():
    selected_risk_id = request.values.get("risk_id", "").strip()
    selected_run_date = request.values.get("run_date", "").strip()
    batch_name = request.values.get("batch_name", "").strip()
    errors = []
    assessment_result = None
    risks = []
    run_dates = []

    try:
        risks = exec_risk_fetch_risks()
        if selected_risk_id:
            run_dates = exec_risk_fetch_run_dates(selected_risk_id)

        if request.method == "POST":
            if not selected_risk_id:
                errors.append("Risk Name is required.")
            if not selected_run_date:
                errors.append("Run Date is required.")
            if not batch_name:
                errors.append("Batch Name is required.")

            if not errors:
                assessment_result = run_risk_assessment(
                    int(selected_risk_id),
                    selected_run_date,
                    batch_name,
                )
                if assessment_result["success"] and assessment_result["batch_id"]:
                    assessment_result["executions"] = exec_risk_fetch_display_rows(
                        assessment_result["batch_id"]
                    )
    except oracledb.Error as exc:
        errors.append(str(exc))
    except ValueError as exc:
        errors.append(str(exc))

    return render_template(
        "exec_risk/exec_risk.html",
        risks=risks,
        run_dates=run_dates,
        selected_risk_id=selected_risk_id,
        selected_run_date=selected_run_date,
        batch_name=batch_name,
        errors=errors,
        assessment_result=assessment_result,
    )


@risk_bp.route("/exec_risk/export/<int:batch_id>")
def exec_risk_export(batch_id):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    headers = [
        "BATCH_ID",
        "RISK_ID",
        "ASSET_NAME",
        "PASS_PCT",
        "RISK_SCORE",
        "RISK_LEVEL",
        "ASSET_ADJ_RISK_SCORE",
        "ASSET_ADJ_RISK_LEVEL",
    ]
    rows = exec_risk_fetch_export_rows(batch_id)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Risk Assessment"
    worksheet.append(headers)

    for cell in worksheet[1]:
        cell.font = Font(bold=True)

    for row in rows:
        worksheet.append(
            [
                int(row[0]) if row[0] is not None else None,
                int(row[1]) if row[1] is not None else None,
                row[2],
                exec_risk_to_number(row[3]),
                exec_risk_to_number(row[4]),
                row[5],
                exec_risk_to_number(row[6]),
                row[7],
            ]
        )

    for column_letter in ("A", "B"):
        for cell in worksheet[column_letter][1:]:
            cell.number_format = "0"

    for column_letter in ("D", "E", "G"):
        for cell in worksheet[column_letter][1:]:
            cell.number_format = "0.00"

    worksheet.column_dimensions["A"].width = 12
    worksheet.column_dimensions["B"].width = 10
    worksheet.column_dimensions["C"].width = 34
    worksheet.column_dimensions["D"].width = 12
    worksheet.column_dimensions["E"].width = 12
    worksheet.column_dimensions["F"].width = 14
    worksheet.column_dimensions["G"].width = 20
    worksheet.column_dimensions["H"].width = 20

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)

    filename = f"risk_assessment_batch_{batch_id}.xlsx"
    return Response(
        output.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
        },
    )
