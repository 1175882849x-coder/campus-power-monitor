from confluent_kafka import KafkaException, Producer
import json
import random
import time
from datetime import datetime, timezone
from uuid import uuid4

BUILDINGS = [
    ("library", "academic", 120),
    ("dorm-a", "residential", 85),
    ("science-hall", "laboratory", 180),
]

power_by_building = {
    building_id: baseline_kw for building_id, _, baseline_kw in BUILDINGS
}

producer = Producer(
    {
        "bootstrap.servers": "127.0.0.1:9092",
        "broker.address.family": "v4",
        "enable.idempotence": True,
        "message.timeout.ms": 5000,
    }
)

TOPIC = "campus-power-readings"


def report_delivery(error, message):
    if error is not None:
        raise KafkaException(error)

    print(
        f"Delivered building={message.key().decode('utf-8')} "
        f"partition={message.partition()} offset={message.offset()}",
        flush=True,
    )


while True:
    for building_id, building_type, baseline_kw in BUILDINGS:
        previous_kw = power_by_building[building_id]
        power_kw = previous_kw + 0.15 * (baseline_kw - previous_kw)
        power_kw += random.gauss(0, 2)
        power_by_building[building_id] = power_kw

        event = {
            "event_id": str(uuid4()),
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "building_id": building_id,
            "building_type": building_type,
            "power_kw": round(power_kw, 2),
            "baseline_kw": baseline_kw,
        }

        producer.produce(
            TOPIC,
            key=building_id.encode("utf-8"),
            value=json.dumps(event).encode("utf-8"),
            on_delivery=report_delivery,
        )
        producer.flush()
        time.sleep(1)
