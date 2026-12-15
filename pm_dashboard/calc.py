"""Pure calculations. No I/O, so every number on the page can be unit-tested."""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

# Bloomberg quotes some markets in minor units (pence, agorot, cents).
MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ILs": ("ILS", 100),
               "ZAr": ("ZAR", 100), "USd": ("USD", 100)}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def num(v) -> float | None:
    """Finite float or None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def ratio(a, b) -> float | None:
    a, b = num(a), num(b)
    if a is None or not b:
        return None
    return a / b


def change(new, old) -> float | None:
    r = ratio(new, old)
    return None if r is None else r - 1


def days_until(d: date | None, today: date) -> int | None:
    if d is None:
        return None
    n = (d - today).days
    return n if n >= 0 else None


# --------------------------------------------------------------------------
# currency
# --------------------------------------------------------------------------
def major_ccy(ccy: str) -> tuple[str, float]:
    """('GBp') -> ('GBP', 100): the major currency and the price divisor."""
    if ccy in MINOR_UNITS:
        return MINOR_UNITS[ccy]
    return (ccy or "USD").upper(), 1.0


def fx_ticker(ccy: str) -> str | None:
    major, _ = major_ccy(ccy)
    return None if major == "USD" else f"{major}USD Curncy"


def usd_per_unit(ccy: str, fx: dict[str, float]) -> float | None:
    """USD value of one quoted price unit. fx maps major ccy -> USD per 1 unit."""
    major, div = major_ccy(ccy)
    rate = 1.0 if major == "USD" else num(fx.get(major))
    return None if rate is None else rate / div


# --------------------------------------------------------------------------
# coverage
# --------------------------------------------------------------------------
def target_price(multiple, eps_fy1, eps_fy2, basis: str = "FY2") -> float | None:
    eps = num(eps_fy1 if basis == "FY1" else eps_fy2)
    m = num(multiple)
    return None if eps is None or m is None else m * eps


def bear_price(bear_eps, bear_multiple, override=None) -> float | None:
    o = num(override)
    if o is not None:
        return o
    e, m = num(bear_eps), num(bear_multiple)
    return None if e is None or m is None else e * m


ACTION_WORDS = (("up", "Upgrade"), ("down", "Downgrade"), ("init", "Initiation"),
                ("new", "Initiation"), ("start", "Initiation"))


def _pick(row: dict, *needles) -> object:
    for k, v in row.items():
        kl = k.lower()
        if any(n in kl for n in needles):
            return v
    return None


def normalize_actions(rows: list[dict], today: date, days: int) -> list[dict]:
    """Bloomberg BEST_ANALYST_RECS_BULK rows -> recent upgrades/downgrades/initiations.
    Column names are matched loosely so small differences between Terminal versions don't matter."""
    from pm_dashboard.bbg import as_date
    out = []
    since = today - timedelta(days=days)
    for r in rows or []:
        code = str(_pick(r, "action") or "").lower()
        action = next((label for word, label in ACTION_WORDS if word in code), None)
        when = as_date(_pick(r, "date"))
        if not action or not when or when < since:
            continue
        out.append({
            "firm": str(_pick(r, "firm") or ""),
            "analyst": str(_pick(r, "analyst") or ""),
            "action": action,
            "rating": str(_pick(r, "recommendation") or ""),
            "target": num(_pick(r, "target")),
            "date": when.isoformat(),
        })
    out.sort(key=lambda a: a["date"], reverse=True)
    return out


def coverage_rows(cov: pd.DataFrame, ref: dict, street1: dict, street2: dict,
                  actions: dict, news: dict, today: date) -> list[dict]:
    rows = []
    for c in cov.to_dict("records"):
        t = c["ticker"]
        r = ref.get(t, {})
        px = num(r.get("PX_LAST"))
        tp = target_price(c.get("target_multiple"), c.get("eps_fy1"), c.get("eps_fy2"), c.get("target_basis", "FY2"))
        bp = bear_price(c.get("bear_eps"), c.get("bear_multiple"), c.get("bear_price"))
        up, down = change(tp, px), change(bp, px)
        from pm_dashboard.bbg import as_date
        ern = as_date(r.get("EXPECTED_REPORT_DT"))
        acts = actions.get(t, [])
        rows.append({
            "ticker": t, "name": c.get("name") or r.get("NAME") or t,
            "analyst": c.get("analyst", ""), "sector": c.get("sector", ""),
            "ccy": r.get("CRNCY") or "", "price": px, "chg_1d": ratio(r.get("CHG_PCT_1D"), 100),
            "eps_fy1": num(c.get("eps_fy1")), "eps_fy2": num(c.get("eps_fy2")),
            "street_fy1": num(street1.get(t)), "street_fy2": num(street2.get(t)),
            "vs_street_fy2": change(c.get("eps_fy2"), street2.get(t)),
            "pe_internal": ratio(px, c.get("eps_fy2")),
            "target_multiple": num(c.get("target_multiple")), "target_basis": c.get("target_basis", "FY2"),
            "target_price": tp, "upside": up,
            "street_target": num(r.get("BEST_TARGET_PRICE")),
            "bear_price": bp, "downside": down,
            "skew": ratio(up, abs(down)) if up is not None and down not in (None, 0) else None,
            "earnings_date": ern.isoformat() if ern else None,
            "days_to_earnings": days_until(ern, today),
            "actions": acts, "news": news.get(t, []),
        })
    return rows


# --------------------------------------------------------------------------
# positions
# --------------------------------------------------------------------------
def usd_prices(prices: pd.DataFrame, ccy: dict[str, str], fx_hist: pd.DataFrame) -> pd.DataFrame:
    """Convert local price history to USD using daily FX history ('TWD' columns)."""
    out = prices.sort_index().ffill().copy()
    fx = fx_hist.reindex(out.index).ffill().bfill() if not fx_hist.empty else fx_hist
    for t in out.columns:
        major, div = major_ccy(ccy.get(t, "USD"))
        if major == "USD":
            out[t] = out[t] / div
        elif major in fx:
            out[t] = out[t] * fx[major] / div
        else:
            out[t] = np.nan
    return out


def returns(prices: pd.DataFrame) -> pd.DataFrame:
    return prices.sort_index().ffill().pct_change(fill_method=None).iloc[1:]


def beta(asset: pd.Series, bench: pd.Series, window: int = 252) -> float | None:
    df = pd.concat([asset, bench], axis=1).dropna().iloc[-window:]
    if len(df) < 20:
        return None
    var = df.iloc[:, 1].var()
    return None if not var else float(df.iloc[:, 0].cov(df.iloc[:, 1]) / var)


def corr(a: pd.Series, b: pd.Series, window: int) -> float | None:
    df = pd.concat([a, b], axis=1).dropna().iloc[-window:]
    if len(df) < 20:
        return None
    v = df.iloc[:, 0].corr(df.iloc[:, 1])
    return num(v)


def position_rows(pos: pd.DataFrame, ref: dict, fx: dict, rets: pd.DataFrame,
                  bench_of: dict[str, str], cov_days: dict[str, int | None]) -> pd.DataFrame:
    rows = []
    for p in pos.to_dict("records"):
        t, s = p["ticker"], p["strategy"]
        r = ref.get(t, {})
        px = num(r.get("PX_LAST"))
        unit = usd_per_unit(r.get("CRNCY") or "USD", fx)
        notional = None if px is None or unit is None else p["quantity"] * px * unit
        bench = bench_of[s]
        b = beta(rets[t], rets[bench]) if t in rets and bench in rets else None
        rows.append({**p, "price": px, "ccy": r.get("CRNCY") or "", "notional_usd": notional,
                     "benchmark": bench, "beta": b, "days_to_earnings": cov_days.get(t)})
    return pd.DataFrame(rows)


def strategy_return_series(pos_rows: pd.DataFrame, rets: pd.DataFrame) -> pd.Series:
    """Daily return of today's holdings run back through history (P&L / gross)."""
    w = pos_rows.dropna(subset=["notional_usd"])
    w = w[w["ticker"].isin(rets.columns)]
    gross = w["notional_usd"].abs().sum()
    if not gross:
        return pd.Series(dtype=float)
    pnl = sum(rets[t].fillna(0) * n for t, n in zip(w["ticker"], w["notional_usd"]))
    return pnl / gross


def strategy_summaries(pos_rows: pd.DataFrame, rets: pd.DataFrame, strategies: pd.DataFrame,
                       windows: list[int], rolling: int = 60, points: int = 252) -> list[dict]:
    out = []
    for s in strategies.to_dict("records"):
        name, bench = s["strategy"], s["benchmark"]
        p = pos_rows[pos_rows["strategy"] == name]
        if p.empty:
            continue
        n = p["notional_usd"].fillna(0)
        core, hedge = p["role"] == "Core", p["role"] == "Hedge"
        core_long, core_short = n[core & (n > 0)].sum(), n[core & (n < 0)].sum()
        core_net, hedge_net = n[core].sum(), n[hedge].sum()
        bn = n * p["beta"].fillna(0)
        series = strategy_return_series(p, rets)
        b = rets[bench] if bench in rets else pd.Series(dtype=float)
        roll = (pd.concat([series, b], axis=1).dropna()
                .pipe(lambda d: d.iloc[:, 0].rolling(rolling).corr(d.iloc[:, 1])).dropna().iloc[-points:]
                if len(series) and len(b) else pd.Series(dtype=float))
        out.append({
            "strategy": name, "benchmark": bench, "positions": int(len(p)),
            "core_long": float(core_long), "core_short": float(core_short),
            "core_net": float(core_net), "hedge": float(hedge_net),
            "net": float(n.sum()), "gross": float(n.abs().sum()),
            "hedge_ratio": ratio(-hedge_net, core_net) if core_net > 0 else None,
            "beta_hedge_ratio": ratio(-bn[hedge].sum(), bn[core].sum()) if bn[core].sum() > 0 else None,
            "net_beta_usd": float(bn.sum()),
            "corr": {str(w): corr(series, b, w) for w in windows},
            "beta": beta(series, b),
            "rolling_corr": [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in roll.items()],
            "missing_prices": sorted(p.loc[p["notional_usd"].isna(), "ticker"]),
        })
    return out
