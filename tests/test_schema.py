from datetime import UTC, datetime

import numpy as np
import pytest

from simulator.replay import MALFORMED_VARIANTS
from simulator.schema import build_message, encode, validate


def msg():
    return build_message("MAC000002", datetime(2013, 3, 31, 0, 30, tzinfo=UTC), 0.219, 231.4)


def test_valid_message():
    m = msg()
    assert m["ts"] == "2013-03-31T00:30:00Z"
    assert validate(encode(m)) == []


def test_naive_datetime_is_treated_as_utc():
    m = build_message("M", datetime(2013, 1, 1, 12, 0), 1.0, 230)
    assert m["ts"] == "2013-01-01T12:00:00Z"


@pytest.mark.parametrize("variant", range(len(MALFORMED_VARIANTS)))
def test_malformed_variants_are_rejected(variant):
    raw = MALFORMED_VARIANTS[variant](msg())
    assert validate(raw), "bozuk mesaj şema doğrulamasından geçmemeli"


def test_extra_field_rejected():
    assert validate(msg() | {"foo": 1})


def test_negative_kwh_is_schema_valid():
    # Negatif değer bir *veri* anomalisidir, şema hatası değil -> DLQ'ya değil tespit katmanına gitmeli
    m = build_message("M", datetime(2013, 1, 1, tzinfo=UTC), -0.3, 230)
    assert validate(m) == []


def test_voltage_out_of_range_rejected():
    assert validate(msg() | {"voltage": float(np.float64(9999))})
