import json
import os
from pathlib import Path

import psycopg
from confluent_kafka import Consumer, KafkaException
from dotenv import load_dotenv

TOPIC = "campus-power-readings"
GROUP_ID = "campus-power-storage"

INSERT_READING = """
INSERT INTO power_readings (
    event_id, observed_at, building_id, building_type, power_kw, baseline_kw
)
VALUES (
    %(event_id)s, %(observed_at)s, %(building_id)s, %(building_type)s,
    %(power_kw)s, %(baseline_kw)s
)
ON CONFLICT (event_id) DO NOTHING
"""


def run_consumer(group_id, statement, action):
    load_dotenv(Path(__file__).with_name(".env"))
    with psycopg.connect(
        host="127.0.0.1",
        port=5432,
        dbname="campus_power",
        user="campus",
        password=os.environ["POSTGRES_PASSWORD"],
        autocommit=True,
    ) as connection:
        consumer = Consumer(
            {
                "bootstrap.servers": "127.0.0.1:9092",
                "broker.address.family": "v4",
                "group.id": group_id,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
            }
        )
        try:
            consumer.subscribe([TOPIC])
            while True:
                message = consumer.poll(1.0)
                if message is None:
                    continue
                if message.error():
                    raise KafkaException(message.error())

                event = json.loads(message.value())
                result = connection.execute(statement, event)
                consumer.commit(message=message, asynchronous=False)
                if result.rowcount:
                    print(
                        f"{action} building={event['building_id']} "
                        f"partition={message.partition()} offset={message.offset()}",
                        flush=True,
                    )
        finally:
            consumer.close()


if __name__ == "__main__":
    try:
        run_consumer(GROUP_ID, INSERT_READING, "Stored")
    except KeyboardInterrupt:
        print("Consumer stopped.")
