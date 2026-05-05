# -*- coding: utf-8 -*-
import oracledb

from ..risk_config import (
    RISK_DB_HOST,
    RISK_DB_PASSWORD,
    RISK_DB_PORT,
    RISK_DB_SERVICE_NAME,
    RISK_DB_USER,
)


def run_risk_get_connection():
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


def run_risk_level(score):
    # Risk skorunu ekranda ve batch execution tablosunda kullanilacak seviyeye cevirir.
    if score <= 10:
        return "Low"
    if score <= 30:
        return "Medium"
    if score <= 60:
        return "High"
    return "Critical"


def run_risk_fetch_assessment(cursor, risk_id):
    sql = """
        SELECT ASSESSMENT_DESCRIPTION
        FROM RISK.RISK_DESCRIPTIONS
        WHERE RISK_ID = :risk_id
    """
    cursor.execute(sql, {"risk_id": risk_id})
    row = cursor.fetchone()
    if not row:
        return None
    return row[0]


def run_risk_has_bad_control_results(cursor, assessment_description, run_date):
    # Pass ve Fail disindaki sonuc degerleri hesaplamayi bozabilecegi icin batch acmadan dururuz.
    sql = """
        SELECT COUNT(*)
        FROM BGDB.GUARDIUM_VA_DETAILS
        WHERE ASSESSMENT_DESCRIPTION = :assessment_description
          AND TRUNC(EXECUTION_DATE) = TO_DATE(:run_date, 'DD-MM-YYYY')
          AND NVL(SCORE_DESCRIPTION, 'NULL') NOT IN ('Pass', 'Fail')
    """
    cursor.execute(
        sql,
        {
            "assessment_description": assessment_description,
            "run_date": run_date,
        },
    )
    return cursor.fetchone()[0] > 0


def run_risk_fetch_detail_rows(cursor, assessment_description, run_date):
    sql = """
        SELECT DATASOURCE_NAME, TEST_DESCRIPTION, SCORE_DESCRIPTION
        FROM BGDB.GUARDIUM_VA_DETAILS
        WHERE ASSESSMENT_DESCRIPTION = :assessment_description
          AND TRUNC(EXECUTION_DATE) = TO_DATE(:run_date, 'DD-MM-YYYY')
          AND SCORE_DESCRIPTION IN ('Pass', 'Fail')
        ORDER BY DATASOURCE_NAME, TEST_DESCRIPTION
    """
    cursor.execute(
        sql,
        {
            "assessment_description": assessment_description,
            "run_date": run_date,
        },
    )
    return cursor.fetchall()


def run_risk_insert_batch(cursor, batch_name, run_date, risk_id):
    # Batch once RUNNING acilir; hesaplama bitince COMPLETED veya FAILED yapilir.
    batch_id_var = cursor.var(oracledb.NUMBER)
    sql = """
        INSERT INTO RISK.RISK_BATCHES
            (BATCH_NAME, RISK_ID, EXEC_DATE, VA_EXECUTION_DATE, STATUS, NOTES)
        VALUES
            (
                :batch_name,
                :risk_id,
                SYSDATE,
                TO_DATE(:run_date, 'DD-MM-YYYY'),
                'RUNNING',
                NULL
            )
        RETURNING BATCH_ID INTO :batch_id
    """
    cursor.execute(
        sql,
        {
            "batch_name": batch_name,
            "run_date": run_date,
            "risk_id": risk_id,
            "batch_id": batch_id_var,
        },
    )
    return int(batch_id_var.getvalue()[0])


def run_risk_update_batch_status(cursor, batch_id, status, notes=None):
    sql = """
        UPDATE RISK.RISK_BATCHES
        SET STATUS = :status,
            NOTES = :notes
        WHERE BATCH_ID = :batch_id
    """
    cursor.execute(
        sql,
        {
            "batch_id": batch_id,
            "status": status,
            "notes": notes,
        },
    )


def run_risk_fetch_asset(cursor, datasource_name):
    sql = """
        SELECT ASSET_ID, RISK_IMPACT
        FROM RISK.RISK_ASSETS
        WHERE DATASOURCE_NAME = :datasource_name
    """
    cursor.execute(sql, {"datasource_name": datasource_name})
    row = cursor.fetchone()
    if not row:
        return None
    return {
        "asset_id": row[0],
        "risk_impact": row[1],
    }


def run_risk_fetch_severity(cursor, test_description):
    sql = """
        SELECT RISK_SEVERITY
        FROM RISK.RISK_CONTROLS
        WHERE TEST_DESCRIPTION = :test_description
    """
    cursor.execute(sql, {"test_description": test_description})
    row = cursor.fetchone()
    if not row:
        return None
    return row[0]


def run_risk_insert_execution(cursor, execution):
    sql = """
        INSERT INTO RISK.RISK_BATCH_EXECUTIONS
            (
                BATCH_ID,
                RISK_ID,
                ASSET_ID,
                EXEC_DATE,
                PASS_PCT,
                RISK_SCORE,
                RISK_LEVEL,
                ASSET_ADJ_RISK_SCORE,
                ASSET_ADJ_RISK_LEVEL
            )
        VALUES
            (
                :batch_id,
                :risk_id,
                :asset_id,
                SYSDATE,
                :pass_pct,
                :risk_score,
                :risk_level,
                :asset_adj_risk_score,
                :asset_adj_risk_level
            )
    """
    cursor.execute(sql, execution)


def run_risk_group_by_datasource(detail_rows):
    grouped_rows = {}
    for datasource_name, test_description, score_description in detail_rows:
        grouped_rows.setdefault(datasource_name, []).append(
            {
                "test_description": test_description,
                "score_description": score_description,
            }
        )
    return grouped_rows


def run_risk_assessment(risk_id, run_date, batch_name):
    result = {
        "success": False,
        "messages": [],
        "batch_id": None,
        "executions": [],
    }

    with run_risk_get_connection() as connection:
        with connection.cursor() as cursor:
            assessment_description = run_risk_fetch_assessment(cursor, risk_id)
            if not assessment_description:
                result["messages"].append("Risk description not found.")
                return result

            if run_risk_has_bad_control_results(cursor, assessment_description, run_date):
                result["messages"].append("Problems in Control Results")
                return result

            detail_rows = run_risk_fetch_detail_rows(
                cursor,
                assessment_description,
                run_date,
            )
            if not detail_rows:
                result["messages"].append("Assessment detail data not found.")
                return result

            grouped_rows = run_risk_group_by_datasource(detail_rows)
            asset_cache = {}
            severity_cache = {}

            try:
                # Batch acmadan once tum datasource ve test tanimlarini kontrol ederiz.
                # Bu kontrollerde hata varsa RISK_BATCHES tablosuna satir eklenmez.
                for datasource_name, tests in grouped_rows.items():
                    asset = run_risk_fetch_asset(cursor, datasource_name)
                    if not asset:
                        raise ValueError(f"{datasource_name} Datasource not found")
                    asset_cache[datasource_name] = asset

                    for test in tests:
                        test_description = test["test_description"]
                        if test_description in severity_cache:
                            continue

                        severity = run_risk_fetch_severity(cursor, test_description)
                        if severity is None:
                            raise ValueError(
                                f"{test_description} TEST_DESCRIPTION not found"
                            )
                        severity_cache[test_description] = severity
            except Exception as exc:
                result["messages"].append(str(exc))
                return result

            batch_id = run_risk_insert_batch(cursor, batch_name, run_date, risk_id)
            result["batch_id"] = batch_id

            try:
                for datasource_name, tests in grouped_rows.items():
                    asset = asset_cache[datasource_name]

                    severity_total = 0
                    weighted_fail_total = 0
                    pass_count = 0

                    for test in tests:
                        severity = severity_cache[test["test_description"]]

                        severity_total += severity
                        if test["score_description"] == "Pass":
                            pass_count += 1
                            test_score = 0
                        else:
                            test_score = 1

                        weighted_fail_total += severity * test_score

                    if severity_total == 0:
                        raise ValueError(
                            f"{datasource_name} severity total is zero"
                        )

                    total_tests = len(tests)
                    pass_pct = round((pass_count / total_tests) * 100, 2)
                    risk_score = round(
                        100 * (weighted_fail_total / severity_total),
                        2,
                    )
                    risk_level = run_risk_level(risk_score)
                    asset_adj_risk_score = round(
                        risk_score * (asset["risk_impact"] / 5),
                        2,
                    )
                    asset_adj_risk_level = run_risk_level(asset_adj_risk_score)

                    execution = {
                        "batch_id": batch_id,
                        "risk_id": risk_id,
                        "asset_id": asset["asset_id"],
                        "pass_pct": pass_pct,
                        "risk_score": risk_score,
                        "risk_level": risk_level,
                        "asset_adj_risk_score": asset_adj_risk_score,
                        "asset_adj_risk_level": asset_adj_risk_level,
                    }
                    run_risk_insert_execution(cursor, execution)

                    result["executions"].append(
                        {
                            "datasource_name": datasource_name,
                            "asset_id": asset["asset_id"],
                            "pass_pct": pass_pct,
                            "risk_score": risk_score,
                            "risk_level": risk_level,
                            "asset_adj_risk_score": asset_adj_risk_score,
                            "asset_adj_risk_level": asset_adj_risk_level,
                        }
                    )

                run_risk_update_batch_status(cursor, batch_id, "COMPLETED")
                connection.commit()
                result["success"] = True
                result["messages"].append("Risk assessment completed.")
                return result

            except Exception as exc:
                run_risk_update_batch_status(cursor, batch_id, "FAILED", str(exc))
                connection.commit()
                result["messages"].append(str(exc))
                return result
