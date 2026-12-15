"""PM dashboard calculations, checked against hand-worked numbers."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from pm_dashboard import calc

TODAY = date(2026, 12, 15)


def test_target_and_bear_prices():
    assert calc.target_price(30, 4.0, 6.0, "FY2") == 180
    assert calc.target_price(30, 4.0, 6.0, "FY1") == 120
    assert calc.target_price(None, 4.0, 6.0) is None
    assert calc.bear_price(4.0, 20) == 80
    assert calc.bear_price(4.0, 20, override=75) == 75       # override wins
    assert calc.bear_price(None, 20) is None


def test_currency_units():
    fx = {"TWD": 1 / 32, "GBP": 1.25}
    assert calc.usd_per_unit("USD", fx) == 1
    assert calc.usd_per_unit("TWD", fx) == pytest.approx(1 / 32)
    assert calc.usd_per_unit("GBp", fx) == pytest.approx(0.0125)  # pence
    assert calc.usd_per_unit("KRW", fx) is None                   # missing rate -> unknown, not 0
    assert calc.fx_ticker("GBp") == "GBPUSD Curncy"
    assert calc.fx_ticker("USD") is None


def test_coverage_row():
    cov = pd.DataFrame([{"ticker": "X US Equity", "name": "X", "analyst": "A", "sector": "S",
                         "eps_fy1": 4.0, "eps_fy2": 5.0, "target_multiple": 30, "target_basis": "FY2",
                         "bear_eps": 4.0, "bear_multiple": 20, "bear_price": None}])
    ref = {"X US Equity": {"PX_LAST": 120.0, "CHG_PCT_1D": 2.5, "CRNCY": "USD",
                           "EXPECTED_REPORT_DT": date(2026, 12, 20)}}
    row = calc.coverage_rows(cov, ref, {}, {"X US Equity": 4.0}, {}, {}, TODAY)[0]
    assert row["target_price"] == 150
    assert row["upside"] == pytest.approx(0.25)
    assert row["bear_price"] == 80
    assert row["downside"] == pytest.approx(-1 / 3)
    assert row["skew"] == pytest.approx(0.75)
    assert row["vs_street_fy2"] == pytest.approx(0.25)
    assert row["chg_1d"] == pytest.approx(0.025)
    assert row["days_to_earnings"] == 5


def test_days_until_past_is_none():
    assert calc.days_until(date(2026, 12, 1), TODAY) is None
    assert calc.days_until(TODAY, TODAY) == 0


def test_normalize_actions_filters_and_sorts():
    rows = [
        {"Firm Name": "A", "Action Code": "upgrade", "Recommendation": "buy", "Target Price": 10, "Date": date(2026, 12, 10)},
        {"Firm Name": "B", "Action Code": "maintain", "Date": date(2026, 12, 11)},
        {"Firm Name": "C", "Action Code": "down", "Date": date(2026, 12, 12)},
        {"Firm Name": "D", "Action Code": "upgrade", "Date": date(2026, 10, 1)},   # too old
        {"Firm Name": "E", "Action Code": "new", "Date": "2026-12-14"},
    ]
    out = calc.normalize_actions(rows, TODAY, 30)
    assert [(a["firm"], a["action"]) for a in out] == [("E", "Initiation"), ("C", "Downgrade"), ("A", "Upgrade")]


def _rets():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2025-01-01", periods=300)
    b = rng.normal(0, 0.01, len(idx))
    return pd.DataFrame({"BENCH": b, "A": 2 * b, "H": b + rng.normal(0, 0.002, len(idx))}, index=idx)


def test_beta_and_corr():
    r = _rets()
    assert calc.beta(r["A"], r["BENCH"]) == pytest.approx(2.0)
    assert calc.corr(r["A"], r["BENCH"], 60) == pytest.approx(1.0)
    assert calc.beta(r["A"].iloc[:5], r["BENCH"].iloc[:5]) is None   # too little data


def test_strategy_hedge_ratios():
    r = _rets()
    pos = pd.DataFrame([
        {"strategy": "S", "ticker": "A", "quantity": 100, "role": "Core"},
        {"strategy": "S", "ticker": "H", "quantity": -50, "role": "Hedge"},
    ])
    ref = {"A": {"PX_LAST": 10.0, "CRNCY": "USD"}, "H": {"PX_LAST": 10.0, "CRNCY": "USD"}}
    rows = calc.position_rows(pos, ref, {}, r, {"S": "BENCH"}, {})
    assert list(rows["notional_usd"]) == [1000, -500]
    strategies = pd.DataFrame([{"strategy": "S", "benchmark": "BENCH"}])
    s = calc.strategy_summaries(rows, r, strategies, [60, 252])[0]
    assert s["core_long"] == 1000 and s["hedge"] == -500 and s["net"] == 500 and s["gross"] == 1500
    assert s["hedge_ratio"] == pytest.approx(0.5)
    # beta: A ~ 2.0, H ~ 1.0  ->  500*1 / (1000*2) = 0.25
    assert s["beta_hedge_ratio"] == pytest.approx(0.25, abs=0.01)
    assert set(s["corr"]) == {"60", "252"}
    assert s["rolling_corr"]


def test_usd_prices_converts_local_and_minor_units():
    idx = pd.bdate_range("2026-01-01", periods=3)
    px = pd.DataFrame({"T": [320.0, 320.0, 320.0], "L": [200.0, 200.0, 200.0]}, index=idx)
    fx = pd.DataFrame({"TWD": [1 / 32, 1 / 32, 1 / 16], "GBP": [1.25] * 3}, index=idx)
    out = calc.usd_prices(px, {"T": "TWD", "L": "GBp"}, fx)
    assert list(out["T"]) == pytest.approx([10, 10, 20])
    assert list(out["L"]) == pytest.approx([2.5] * 3)
