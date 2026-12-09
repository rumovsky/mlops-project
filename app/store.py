import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3, autocommit=True, row_factory=dict_row)


def insert_measurements(rows, source):
    identifiers = [uuid4() for _ in rows]
    with connect() as db, db.transaction(), db.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO measurements (id, machine, source, features, actual_failure)
               VALUES (%s, %s, %s, %s, %s)""",
            [(identifier, row["machine"], source, Jsonb(row["features"]), row.get("actual_failure"))
             for identifier, row in zip(identifiers, rows)],
        )
    return identifiers


def measurement(identifier):
    with connect() as db:
        return db.execute(
            """SELECT equipment_metrics.*, measurements.features FROM equipment_metrics
               JOIN measurements USING (id) WHERE id = %s""", (identifier,),
        ).fetchone()


def dashboard(minutes, source, machine, outcome, limit):
    filters = """
        WHERE created_at >= now() - make_interval(mins => %s)
          AND (%s = 'all' OR source = %s)
          AND (%s = '' OR machine = %s)
          AND (%s = 'all' OR (%s = 'pending' AND completed_at IS NULL)
                OR (%s = 'alert' AND alert IS TRUE) OR (%s = 'normal' AND alert IS FALSE))
    """
    args = (minutes, source, source, machine, machine, outcome, outcome, outcome, outcome)
    width = max(60, minutes * 60 // 30)
    with connect() as db, db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        totals = db.execute(
            """SELECT count(*) AS received, count(completed_at) AS scored,
                      count(*) FILTER (WHERE alert) AS alerts,
                      count(*) FILTER (WHERE alert IS TRUE AND actual_failure IS TRUE) AS tp,
                      count(*) FILTER (WHERE alert IS TRUE AND actual_failure IS FALSE) AS fp,
                      count(*) FILTER (WHERE alert IS FALSE AND actual_failure IS TRUE) AS fn,
                      count(*) FILTER (WHERE alert IS FALSE AND actual_failure IS FALSE) AS tn,
                      percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
               FROM equipment_metrics """ + filters, args,
        ).fetchone()
        chart = db.execute(
            """SELECT date_bin(make_interval(secs => %s), created_at, TIMESTAMPTZ '2000-01-01') AS at,
                      count(*) AS received, count(*) FILTER (WHERE alert) AS alerts
               FROM equipment_metrics """ + filters + " GROUP BY 1 ORDER BY 1", (width, *args),
        ).fetchall()
        history = db.execute(
            "SELECT * FROM equipment_metrics " + filters + " ORDER BY created_at DESC, id DESC LIMIT %s",
            (*args, limit),
        ).fetchall()
    return {"totals": totals, "chart": chart, "history": history, "bucket_seconds": width}
