import json
from collections import Counter

import numpy as np

from simulator.anomalies import AnomalyInjector
from simulator.data import synthetic_readings
from simulator.replay import ChaosConfig, Replayer
from simulator.schema import validate
from simulator.sinks import MemoryLabelSink, MemorySink


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.slept = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.slept += s


def make(chaos, n_meters=20, days=2, rates=None, seed=0):
    df = synthetic_readings(n_meters=n_meters, days=days, seed=seed)
    clock = FakeClock()
    sink, labels = MemorySink(), MemoryLabelSink()
    inj = AnomalyInjector(np.random.default_rng(seed), daily_rates=rates if rates is not None else {})
    r = Replayer(
        df, sink, labels, inj, speed=1800, chaos=chaos, rng=np.random.default_rng(seed), clock=clock, sleep=clock.sleep
    )
    return df, r, sink, labels, clock


def test_clean_replay_sends_every_reading_once_and_paces_time():
    df, r, sink, _, clock = make(ChaosConfig(0, 0, malformed_rate=0))
    stats = r.run()
    assert stats.sent == len(df) == sink.count
    keys = Counter((json.loads(v)["meter_id"], json.loads(v)["ts"]) for _, v in sink.messages)
    assert max(keys.values()) == 1
    # 2 gün = 96 adım, 30 dk/adım, x1800 -> adım başı 1 sn -> ~95 sn bekleme
    assert abs(clock.slept - (96 - 1)) < 1e-6
    assert all(validate(v) == [] for _, v in sink.messages[:200])


def test_keys_are_meter_ids():
    _, r, sink, _, _ = make(ChaosConfig(0, 0, malformed_rate=0))
    r.run(max_steps=3)
    assert all(json.loads(v)["meter_id"] == k for k, v in sink.messages)


def test_duplicates_keep_event_id():
    df, r, sink, _, _ = make(ChaosConfig(duplicate_rate=0.2, late_rate=0, malformed_rate=0))
    stats = r.run()
    assert stats.duplicates > 0 and stats.sent == len(df) + stats.duplicates
    ids = Counter(json.loads(v)["event_id"] for _, v in sink.messages)
    assert sum(c - 1 for c in ids.values()) == stats.duplicates


def test_late_messages_arrive_out_of_order_but_all_arrive():
    df, r, sink, _, _ = make(ChaosConfig(duplicate_rate=0, late_rate=0.05, malformed_rate=0))
    stats = r.run()
    assert stats.late > 0 and stats.sent == len(df)
    ts = [json.loads(v)["ts"] for _, v in sink.messages]
    assert ts != sorted(ts), "geç mesajlar sırayı bozmalı"


def test_malformed_messages_are_invalid():
    _, r, sink, _, _ = make(ChaosConfig(0, 0, malformed_rate=0.05))
    stats = r.run()
    invalid = sum(1 for _, v in sink.messages if validate(v))
    assert stats.malformed > 0 and invalid == stats.malformed


def test_labels_are_written():
    _, r, _, labels, _ = make(
        ChaosConfig(0, 0, malformed_rate=0),
        n_meters=30,
        days=5,
        rates={"zero": 0.5, "spike": 0.5, "freeze": 0.5, "negative": 0.5, "night_theft": 0.5},
    )
    stats = r.run()
    assert stats.labels == len(labels.labels) > 0
