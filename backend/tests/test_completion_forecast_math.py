"""P1-4 completion forecast: pure arithmetic (no database).

Covers the EWMA (oldest value first, seeded by the first value), the minimum history rule (no rate and no date
with fewer than 3 production days), the confidence bands, working-day rounding, delay and the shipment target.

Run: docker compose exec -T backend pytest tests/test_completion_forecast_math.py -q
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.production import completion_forecast_math as fm


def test_ewma_is_seeded_by_the_first_value_and_reads_oldest_first():
    # alpha 0.5: s0=10, s1=0.5*20+0.5*10=15, s2=0.5*30+0.5*15=22.5
    assert fm.ewma([10, 20, 30], alpha=0.5) == pytest.approx(22.5)
    # Reversed order gives a different answer, so the order matters: s0=30, s1=25, s2=17.5.
    assert fm.ewma([30, 20, 10], alpha=0.5) == pytest.approx(17.5)


def test_ewma_default_alpha_and_single_value():
    # alpha 0.3: s0=10, s1=0.3*20+0.7*10=13, s2=0.3*30+0.7*13=18.1
    assert fm.ewma([10, 20, 30]) == pytest.approx(18.1)
    assert fm.ewma([7]) == pytest.approx(7.0)


def test_ewma_rejects_no_values_and_bad_alpha():
    assert fm.ewma([]) is None
    with pytest.raises(ValueError):
        fm.ewma([1, 2], alpha=0)
    with pytest.raises(ValueError):
        fm.ewma([1, 2], alpha=1.5)


def test_daily_rate_needs_three_production_days():
    assert fm.daily_rate([10, 10]) is None
    assert fm.daily_rate([10, 10, 10]) == pytest.approx(10.0)


def test_daily_rate_is_none_for_zero_or_negative_output():
    assert fm.daily_rate([0, 0, 0]) is None
    assert fm.daily_rate([-5, -5, -5]) is None


def test_confidence_bands_follow_data_days():
    assert fm.confidence_for_data_days(3) == "LOW"
    assert fm.confidence_for_data_days(4) == "LOW"
    assert fm.confidence_for_data_days(5) == "MEDIUM"
    assert fm.confidence_for_data_days(13) == "MEDIUM"
    assert fm.confidence_for_data_days(14) == "HIGH"


def test_working_days_needed_rounds_up_and_handles_edges():
    assert fm.working_days_needed(100, 18.1) == 6  # 5.52 -> 6
    assert fm.working_days_needed(0, 18.1) == 0
    assert fm.working_days_needed(-5, 18.1) == 0
    assert fm.working_days_needed(100, None) is None
    assert fm.working_days_needed(100, 0) is None


def test_working_days_needed_does_not_round_up_an_exact_float_quotient():
    # 1.1 / 0.1 is 11.000000000000002 in floating point; without the guard ceil() would give 12, not 11.
    assert fm.working_days_needed(1.1, 0.1) == 11


def test_delay_days_is_never_negative():
    assert fm.delay_days(date(2027, 1, 10), date(2027, 1, 8)) == 2
    assert fm.delay_days(date(2027, 1, 8), date(2027, 1, 10)) == 0


def test_shipment_target_is_delivery_minus_buffer_and_none_without_a_date():
    assert fm.shipment_target(date(2027, 1, 20), 3) == date(2027, 1, 17)
    assert fm.shipment_target(date(2027, 1, 20), 0) == date(2027, 1, 20)
    assert fm.shipment_target(None, 3) is None
