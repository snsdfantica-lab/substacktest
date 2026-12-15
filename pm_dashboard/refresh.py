"""Build the PM dashboard once. Task Scheduler runs this every 15 minutes.

    python -m pm_dashboard.refresh                       # normal run (uses config.yaml)
    python -m pm_dashboard.refresh --backfill-days 250   # first run: seed history from current positions
    python -m pm_dashboard.refresh --fake --out DIR      # made-up data, no Bloomberg or workbook needed

If Bloomberg isn't reachable, the last good page is re-rendered with a "stale" banner.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import yaml

from pm_dashboard import calc, news, render
from pm_dashboard.bbg import Blpapi, BloombergError, FakeBloomberg
from pm_dashboard.history import History, summarize
from pm_dashboard.workbook import read_inputs

log = logging.getLogger("pm_dashboard")
HERE = Path(__file__).resolve().parent
REF_FIELDS = ["PX_LAST", "CHG_PCT_1D", "CRNCY", "NAME", "BEST_TARGET_PRICE", "EXPECTED_REPORT_DT"]
HISTORY_DAYS = 400          # calendar days of prices for beta/correlation (≈ 275 trading days)


def load_config(path: Path | None) -> dict:
    path = path or HERE / "config.yaml"
    if not path.exists():
        raise SystemExit(f"config not found: {path}. Copy config.example.yaml to config.yaml and edit it.")
    return yaml.safe_load(path.read_text()) or {}


def _price_history(bbg, tickers, fx_tickers, today, cache_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily closes up to yesterday, cached once per day (history doesn't change intraday)."""
    cache = cache_dir / f"bdh_{today.isoformat()}.pkl"
    key = sorted(set(tickers) | set(fx_tickers))
    if cache.exists():
        cached = pd.read_pickle(cache)
        if cached.get("key") == key:
            return cached["px"], cached["fx"]
    start = today - timedelta(days=HISTORY_DAYS)
    px = bbg.bdh(tickers, "PX_LAST", start, today - timedelta(days=1))
    fx = bbg.bdh(fx_tickers, "PX_LAST", start, today - timedelta(days=1)) if fx_tickers else pd.DataFrame()
    cache_dir.mkdir(parents=True, exist_ok=True)
    for old in cache_dir.glob("bdh_*.pkl"):
        old.unlink()
    pd.to_pickle({"key": key, "px": px, "fx": fx}, cache)
    return px, fx


def build(cfg: dict, bbg, today: date, hist: History | None, backfill_days: int = 0,
          now: datetime | None = None, fetch_news: bool = True, simulate_days: int = 0) -> dict:
    """simulate_days (preview only): replay that many past trading days as if the job had
    run on each, so the sample page shows live-style history."""
    now = now or datetime.now()
    out_dir = Path(cfg["output_dir"])
    inp = read_inputs(cfg["workbook"], cfg.get("sheets"), cfg.get("columns"))
    cov, pos, strategies = inp.coverage, inp.positions, inp.strategies
    cov_t = list(cov["ticker"])
    pos_t = list(dict.fromkeys(pos["ticker"]))
    bench_of = dict(zip(strategies["strategy"], strategies["benchmark"]))
    benches = list(dict.fromkeys(strategies["benchmark"]))
    all_t = list(dict.fromkeys(cov_t + pos_t + benches))

    # --- snapshot data ---------------------------------------------------------
    ref = bbg.bdp(all_t, REF_FIELDS)
    st1 = {t: r.get("BEST_EPS") for t, r in bbg.bdp(cov_t, ["BEST_EPS"], {"BEST_FPERIOD_OVERRIDE": "1BF"}).items()}
    st2 = {t: r.get("BEST_EPS") for t, r in bbg.bdp(cov_t, ["BEST_EPS"], {"BEST_FPERIOD_OVERRIDE": "2BF"}).items()}
    ccy = {t: (ref.get(t, {}).get("CRNCY") or "USD") for t in all_t}
    fx_t = sorted({calc.fx_ticker(c) for c in ccy.values()} - {None})
    fx_live = {k.split("USD")[0]: v.get("PX_LAST") for k, v in bbg.bdp(fx_t, ["PX_LAST"]).items()} if fx_t else {}
    act_days = int(cfg.get("broker_actions_days", 30))
    actions = {t: calc.normalize_actions(bbg.bds(t, "BEST_ANALYST_RECS_BULK"), today, act_days) for t in cov_t}

    # --- price history (+ today's live row) -----------------------------------------
    px, fxh = _price_history(bbg, pos_t + benches, fx_t, today, out_dir / "cache")
    fxh = fxh.rename(columns=lambda c: c.split("USD")[0])
    trading_today = today.weekday() < 5
    if trading_today:
        ts = pd.Timestamp(today)
        px.loc[ts] = [calc.num(ref.get(t, {}).get("PX_LAST")) for t in px.columns]
        if not fxh.empty:
            fxh.loc[ts] = [calc.num(fx_live.get(c)) for c in fxh.columns]
    px, fxh = px.sort_index(), fxh.sort_index()
    usd = calc.usd_prices(px, ccy, fxh)
    rets = calc.returns(usd)

    # --- coverage & positions -------------------------------------------------------
    if fetch_news:
        news_by, news_errors = news.collect(cov_t, cfg.get("news", {}), today, hist, out_dir / "cache")
    else:
        news_by, news_errors = {}, []
    cov_rows = calc.coverage_rows(cov, ref, st1, st2, actions, news_by, today)
    days_map = {r["ticker"]: r["days_to_earnings"] for r in cov_rows}
    pos_rows = calc.position_rows(pos, ref, fx_live, rets, bench_of, days_map)
    windows = [int(w) for w in cfg.get("correlation_windows", [60, 252])]
    strat = calc.strategy_summaries(pos_rows, rets, strategies, windows)

    # --- history -------------------------------------------------------------------------
    perf, hist_note = {"strategies": [], "by_strategy": {}}, None
    if hist is not None:
        for ts in [i for i in usd.index if i.date() < today][-simulate_days:] if simulate_days else []:
            hist.update(ts.date(), pos, usd)
        if trading_today:
            hist.update(today, pos, usd)
        if backfill_days:
            n = hist.backfill(today, pos, usd, backfill_days)
            log.info("backfilled %d days from current positions (marked 'backcast')", n)
        perf = summarize(hist.daily(), today)
        if not perf["strategies"]:
            hist_note = "History starts after the second refresh day (P&L needs a prior close)."

    upcoming_days = int(cfg.get("upcoming_earnings_days", 14))
    upcoming = sorted([r for r in cov_rows if r["days_to_earnings"] is not None
                       and r["days_to_earnings"] <= upcoming_days], key=lambda r: r["days_to_earnings"])
    warnings = []
    missing_px = sorted(t for t in all_t if calc.num(ref.get(t, {}).get("PX_LAST")) is None)
    if missing_px:
        warnings.append(f"No Bloomberg price for: {', '.join(missing_px)}")
    if any(calc.usd_per_unit(c, fx_live) is None for c in ccy.values()):
        warnings.append("Some FX rates are missing; those positions show no USD notional.")
    warnings += [f"News: {e}" for e in news_errors]

    pos_out = pos_rows.where(pd.notna(pos_rows), None).to_dict("records")
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "stale": None,
        "bbg_link_format": (cfg.get("bloomberg") or {}).get("link_format") or "",
        "settings": {"broker_actions_days": act_days, "news_days": int(cfg.get("news", {}).get("lookback_days", 7)),
                     "upcoming_days": upcoming_days, "windows": windows},
        "coverage": cov_rows,
        "upcoming": [{"ticker": r["ticker"], "name": r["name"], "days": r["days_to_earnings"],
                      "date": r["earnings_date"]} for r in upcoming],
        "strategies": strat,
        "positions": pos_out,
        "performance": perf,
        "history_note": hist_note,
        "warnings": warnings,
    }


def _fake_config(out: Path) -> dict:
    from pm_dashboard.make_template import write, FULL
    wb = write(out / "sample_book.xlsx", FULL)
    return {"workbook": str(wb), "output_dir": str(out), "history_db": str(out / "history.sqlite"),
            "news": {"twse_mops": False}, "upcoming_earnings_days": 30}


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path)
    p.add_argument("--backfill-days", type=int, default=0)
    p.add_argument("--fake", action="store_true", help="made-up data; no Bloomberg or workbook needed")
    p.add_argument("--out", type=Path, help="output folder (overrides config)")
    a = p.parse_args(argv if argv is not None else sys.argv[1:])

    if a.fake:
        out = a.out or HERE / "output"
        (out / "history.sqlite").unlink(missing_ok=True)        # fresh sample history each time
        cfg = _fake_config(out)
    else:
        cfg = load_config(a.config)
        if a.out:
            cfg["output_dir"] = str(a.out)
    out_dir = Path(cfg["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    last_good = out_dir / "last_good.json"
    today = date.today()

    bbg = hist = None
    try:
        if a.fake:
            bbg = FakeBloomberg(today)
        else:
            b = cfg.get("bloomberg") or {}
            bbg = Blpapi(b.get("host", "localhost"), int(b.get("port", 8194)))
        hist = History(cfg.get("history_db") or out_dir / "history.sqlite")
        data = build(cfg, bbg, today, hist, a.backfill_days, fetch_news=not a.fake,
                     simulate_days=25 if a.fake else 0)
        data["sample"] = bool(a.fake)
        last_good.write_text(json.dumps(data, default=str))
    except BloombergError as e:
        log.error("Bloomberg unavailable: %s", e)
        if not last_good.exists():
            log.error("no previous data to fall back on")
            return 1
        data = json.loads(last_good.read_text())
        data["stale"] = {"since": data["generated_at"], "reason": str(e),
                         "checked_at": datetime.now().isoformat(timespec="seconds")}
    finally:
        if bbg is not None:
            bbg.close()
        if hist is not None:
            hist.close()

    path = render.write(out_dir / "dashboard.html", data)
    log.info("dashboard written: %s%s", path, " (STALE)" if data.get("stale") else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
