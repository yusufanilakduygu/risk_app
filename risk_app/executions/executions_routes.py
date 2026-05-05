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


def executions_get_connection():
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


def executions_fetch_risks():
    sql = """
        SELECT DISTINCT d.RISK_ID, d.RISK_NAME
        FROM RISK.RISK_BATCHES b
        JOIN RISK.RISK_DESCRIPTIONS d
            ON d.RISK_ID = b.RISK_ID
        WHERE b.STATUS = 'COMPLETED'
        ORDER BY d.RISK_NAME
    """

    with executions_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql)
            return [
                {
                    "risk_id": row[0],
                    "risk_name": row[1],
                }
                for row in cursor.fetchall()
            ]


def executions_fetch_batches(risk_id):
    sql = """
        SELECT
            BATCH_ID,
            'Batch ID : ' || BATCH_ID || ' ' || BATCH_NAME || ' ' ||
                TO_CHAR(VA_EXECUTION_DATE, 'DD-MM-YYYY') AS BATCH_LABEL
        FROM RISK.RISK_BATCHES
        WHERE RISK_ID = :risk_id
          AND STATUS = 'COMPLETED'
        ORDER BY VA_EXECUTION_DATE DESC, BATCH_ID DESC
    """

    with executions_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"risk_id": risk_id})
            return [
                {
                    "batch_id": row[0],
                    "batch_label": row[1],
                }
                for row in cursor.fetchall()
            ]


def executions_fetch_details(batch_id):
    sql = """
        SELECT
            d.RISK_NAME,
            a.ASSET_NAME,
            b.VA_EXECUTION_DATE,
            e.PASS_PCT,
            e.RISK_SCORE,
            e.RISK_LEVEL,
            e.ASSET_ADJ_RISK_SCORE,
            e.ASSET_ADJ_RISK_LEVEL
        FROM RISK.RISK_BATCH_EXECUTIONS e
        JOIN RISK.RISK_BATCHES b
            ON b.BATCH_ID = e.BATCH_ID
        JOIN RISK.RISK_DESCRIPTIONS d
            ON d.RISK_ID = b.RISK_ID
        JOIN RISK.RISK_ASSETS a
            ON a.ASSET_ID = e.ASSET_ID
        WHERE e.BATCH_ID = :batch_id
        ORDER BY a.ASSET_NAME
    """

    with executions_get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(sql, {"batch_id": batch_id})
            return [
                {
                    "risk_name": row[0],
                    "asset_name": row[1],
                    "va_execution_date": row[2],
                    "pass_pct": row[3],
                    "risk_score": row[4],
                    "risk_level": row[5],
                    "asset_adj_risk_score": row[6],
                    "asset_adj_risk_level": row[7],
                }
                for row in cursor.fetchall()
            ]


def executions_to_number(value):
    if value is None:
        return None
    return float(value)


@risk_bp.route("/executions")
def executions_list():
    selected_risk_id = request.args.get("risk_id", "").strip()
    selected_batch_id = request.args.get("batch_id", "").strip()
    risks = []
    batches = []
    detail_rows = []
    errors = []

    try:
        risks = executions_fetch_risks()
        if selected_risk_id:
            batches = executions_fetch_batches(selected_risk_id)
        if selected_batch_id:
            detail_rows = executions_fetch_details(selected_batch_id)
    except oracledb.Error as exc:
        errors.append(str(exc))

    return render_template(
        "executions/executions_list.html",
        risks=risks,
        batches=batches,
        detail_rows=detail_rows,
        selected_risk_id=selected_risk_id,
        selected_batch_id=selected_batch_id,
        errors=errors,
    )


@risk_bp.route("/executions/export/<int:batch_id>")
def executions_export(batch_id):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    headers = [
        "RISK_NAME",
        "ASSET_NAME",
        "VA_EXECUTION_DATE",
        "PASS_PCT",
        "RISK_SCORE",
        "RISK_LEVEL",
        "ASSET_ADJ_RISK_SCORE",
        "ASSET_ADJ_RISK_LEVEL",
    ]
    detail_rows = executions_fetch_details(batch_id)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Executions"
    worksheet.append(headers)

    for cell in worksheet[1]:
        cell.font = Font(bold=True)

    for row in detail_rows:
        worksheet.append(
            [
                row["risk_name"],
                row["asset_name"],
                row["va_execution_date"],
                executions_to_number(row["pass_pct"]),
                executions_to_number(row["risk_score"]),
                row["risk_level"],
                executions_to_number(row["asset_adj_risk_score"]),
                row["asset_adj_risk_level"],
            ]
        )

    for cell in worksheet["C"][1:]:
        cell.number_format = "DD-MM-YYYY"

    for column_letter in ("D", "E", "G"):
        for cell in worksheet[column_letter][1:]:
            cell.number_format = "0.00"

    worksheet.column_dimensions["A"].width = 28
    worksheet.column_dimensions["B"].width = 34
    worksheet.column_dimensions["C"].width = 18
    worksheet.column_dimensions["D"].width = 12
    worksheet.column_dimensions["E"].width = 12
    worksheet.column_dimensions["F"].width = 14
    worksheet.column_dimensions["G"].width = 20
    worksheet.column_dimensions["H"].width = 20

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)

    filename = f"executions_batch_{batch_id}.xlsx"
    return Response(
        output.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
        },
    )
