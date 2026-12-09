import json
import logging
import os
from time import perf_counter, sleep
from uuid import UUID

import pika
import psycopg

from app import store
from app.model import load_artifact, score

QUEUE = "equipment.measurements.v1"
POLL_SECONDS = 0.25


def log(event, **details):
    logging.info(json.dumps({"event": event, **details}, ensure_ascii=False))


def publish_pending(db, channel):
    with db.transaction():
        rows = db.execute(
            """SELECT id FROM measurements WHERE published_at IS NULL
               ORDER BY created_at, id LIMIT 32 FOR UPDATE SKIP LOCKED""",
        ).fetchall()
        for row in rows:
            identifier = row["id"]
            channel.basic_publish(
                exchange="", routing_key=QUEUE, body=str(identifier).encode(), mandatory=True,
                properties=pika.BasicProperties(delivery_mode=2, message_id=str(identifier)),
            )
            db.execute("UPDATE measurements SET published_at = clock_timestamp() WHERE id = %s", (identifier,))
    return bool(rows)


def consume(db, channel, model):
    delivery, _, payload = channel.basic_get(QUEUE, auto_ack=False)
    if delivery is None:
        return False
    try:
        identifier = UUID(payload.decode())
    except ValueError:
        channel.basic_reject(delivery.delivery_tag, requeue=False)
        log("invalid_broker_message")
        return True
    with db.transaction():
        row = db.execute(
            "SELECT features FROM measurements WHERE id = %s AND completed_at IS NULL FOR UPDATE",
            (identifier,),
        ).fetchone()
        if row is not None:
            started = perf_counter()
            probability = score(model, row["features"])
            duration = (perf_counter() - started) * 1000
            alert = probability >= model["threshold"]
            db.execute(
                """UPDATE measurements SET score = %s, alert = %s, model_version = %s,
                          inference_ms = %s, completed_at = clock_timestamp() WHERE id = %s""",
                (probability, alert, model["version"], duration, identifier),
            )
    channel.basic_ack(delivery.delivery_tag)
    if row is not None:
        log("measurement_scored", id=str(identifier), score=round(probability, 4), alert=alert,
            model=model["version"], inference_ms=round(duration, 3))
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    model = load_artifact("model.json")
    log("model_loaded", version=model["version"], threshold=model["threshold"])
    parameters = pika.URLParameters(os.environ["BROKER_URL"])
    parameters.heartbeat = 30
    parameters.blocked_connection_timeout = 8
    while True:
        try:
            with store.connect() as db, pika.BlockingConnection(parameters) as connection:
                channel = connection.channel()
                channel.queue_declare(queue=QUEUE, durable=True)
                channel.confirm_delivery()
                log("broker_connected", queue=QUEUE)
                while True:
                    published = publish_pending(db, channel)
                    consumed = False
                    for _ in range(32):
                        if not consume(db, channel, model):
                            break
                        consumed = True
                    connection.process_data_events(time_limit=0 if published or consumed else POLL_SECONDS)
        except (psycopg.Error, pika.exceptions.AMQPError, OSError) as error:
            log("connection_retry", error=type(error).__name__)
            sleep(2)


if __name__ == "__main__":
    main()
