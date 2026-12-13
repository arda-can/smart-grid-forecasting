"""Topic'e akan mesaj hızını ölçer (Aşama 1 "bitti" kriteri: saniyede yüzlerce mesaj).

uv run python scripts/topic_rate.py --seconds 10
"""

from __future__ import annotations

import argparse
import os
import time

from confluent_kafka import Consumer, TopicPartition


def end_offsets(c: Consumer, topic: str) -> int:
    md = c.list_topics(topic, timeout=10).topics[topic]
    total = 0
    for pid in md.partitions:
        _, hi = c.get_watermark_offsets(TopicPartition(topic, pid), timeout=10)
        total += hi
    return total


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--bootstrap", default=os.environ.get("KAFKA_BOOTSTRAP", "localhost:19092"))
    p.add_argument("--topic", default="meter.readings")
    p.add_argument("--seconds", type=float, default=10)
    a = p.parse_args()

    c = Consumer({"bootstrap.servers": a.bootstrap, "group.id": "topic-rate-probe", "enable.auto.commit": False})
    n0, t0 = end_offsets(c, a.topic), time.monotonic()
    time.sleep(a.seconds)
    n1, t1 = end_offsets(c, a.topic), time.monotonic()
    c.close()
    print(f"{a.topic}: toplam={n1}  son {a.seconds:.0f} sn: {n1 - n0} mesaj  ->  {(n1 - n0) / (t1 - t0):.0f} msg/s")


if __name__ == "__main__":
    main()
