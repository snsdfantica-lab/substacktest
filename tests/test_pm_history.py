"""Core-vs-hedge P&L history, checked by hand."""

from datetime import date

import pandas as pd
import pytest

from pm_dashboard.history import History, daily_pnl, summarize

POS = pd.DataFrame([
    {"strategy": "S", "ticker": "A", "role": "Core", "quantity": 100},
    {"strategy": "S", "ticker": "H", "role": "Hedge", "quantity": -50},
])


def closes(rows):
    idx = pd.to_datetime([r[0] for r in rows])
    return pd.DataFrame({"A": [r[1] for r in rows], "H": [r[2] for r in rows]}, index=idx)


def test_daily_pnl_by_leg():
    px = closes([("2026-12-14", 10, 20), ("2026-12-15", 9, 19)])
    h = POS.rename(columns={"quantity": "qty"})
    r = daily_pnl(h, px, date(2026, 12, 14), date(2026, 12, 15))[0]
    assert r["core_pnl"] == -100            # 100 x (9 - 10)
    assert r["hedge_pnl"] == 50             # -50 x (19 - 20)
    assert r["net_pnl"] == -50
    assert r["core_gross_prev"] == 1000 and r["hedge_gross_prev"] == 1000


def test_update_first_run_then_next_day_then_gap(tmp_path):
    h = History(tmp_path / "h.sqlite")
    px = closes([("2026-12-14", 10, 20), ("2026-12-15", 9, 19), ("2026-12-16", 10, 21),
                 ("2026-12-17", 11, 21), ("2026-12-18", 12, 22)])
    # day 1: positions only, no P&L yet
    assert h.update(date(2026, 12, 14), POS, px) == {"gapfill": 0, "live": 0}
    # day 2: P&L from day-1 holdings
    assert h.update(date(2026, 12, 15), POS, px)["live"] == 1
    # intraday re-run on the same day overwrites, never double-counts
    h.update(date(2026, 12, 15), POS, px)
    d = h.daily()
    assert len(d) == 1 and d.iloc[0]["core_pnl"] == -100
    # PC off on 16th and 17th: next run on 18th fills both
    stats = h.update(date(2026, 12, 18), POS, px)
    assert stats == {"gapfill": 2, "live": 1}
    d = h.daily().set_index("date")
    assert list(d["source"]) == ["live", "gapfill", "gapfill", "live"]
    assert d.loc["2026-12-16", "core_pnl"] == 100 and d.loc["2026-12-16", "hedge_pnl"] == -100


def test_backfill_flags_rows_and_stops_before_real_history(tmp_path):
    h = History(tmp_path / "h.sqlite")
    px = closes([("2026-12-10", 10, 20), ("2026-12-11", 11, 20), ("2026-12-14", 10, 20), ("2026-12-15", 9, 19)])
    h.update(date(2026, 12, 14), POS, px)
    h.update(date(2026, 12, 15), POS, px)
    n = h.backfill(date(2026, 12, 15), POS, px, days=250)
    d = h.daily().set_index("date")
    assert n == 2       # 11th and 14th (the first run has positions but no P&L); 10th has no prior day
    assert d.loc["2026-12-11", "source"] == "backcast"
    assert d.loc["2026-12-14", "source"] == "backcast"
    assert d.loc["2026-12-15", "source"] == "live"
    assert h.backfill(date(2026, 12, 15), POS, px, days=250) == 2   # re-runnable, no duplicates
    assert len(h.daily()) == 3


def test_summarize_periods_offset_and_hit_rate():
    daily = pd.DataFrame({
        "date": pd.to_datetime(["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]),
        "strategy": ["S"] * 4,
        "core_pnl": [50.0, -100.0, -200.0, 300.0],
        "hedge_pnl": [-10.0, 40.0, -20.0, -60.0],
        "net_pnl": [40.0, -60.0, -220.0, 240.0],
        "core_gross_prev": [1000.0] * 4, "hedge_gross_prev": [500.0] * 4,
        "source": ["backcast", "live", "live", "live"],
    })
    s = summarize(daily, date(2026, 12, 3))
    assert s["strategies"] == ["All strategies", "S"]
    S = s["by_strategy"]["S"]
    assert S["periods"]["day"]["core"] == 300 and S["periods"]["day"]["offset"] == pytest.approx(0.2)
    assert S["periods"]["mtd"] == {"core": 0.0, "hedge": -40.0, "net": -40.0, "offset": None}
    assert S["periods"]["ytd"]["core"] == 50
    assert S["hit_rate"]["real"] == {"rate": 0.5, "n": 2}       # hedge made money on 1 of 2 down days
    assert S["first_real_date"] == "2026-12-01"
    assert S["monthly"][0]["month"] == "2026-12" and S["monthly"][1]["backcast_days"] == 1
    assert S["worst_core_days"][0]["date"] == "2026-12-02"
    assert S["cumulative"][-1][1:4] == [50, -50, 0]
