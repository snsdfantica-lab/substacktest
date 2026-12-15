"""End-of-day history of positions and of core-vs-hedge P&L, in a local SQLite file.

Daily P&L of a position = yesterday's quantity x (today's USD close - yesterday's USD close).
That is P&L from holdings at the prior close: it ignores intraday trading, fees and dividends.

Rows carry a `source`:
    live      written by a refresh on that day
    gapfill   a day the PC missed, filled from Bloomberg closes using the last stored positions
    backcast  seeded from *current* positions (--backfill-days); not a real track record
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions_eod (
    date TEXT, strategy TEXT, ticker TEXT, role TEXT, qty REAL, usd_close REAL, notional_usd REAL,
    PRIMARY KEY (date, strategy, ticker, role));
CREATE TABLE IF NOT EXISTS strategy_daily (
    date TEXT, strategy TEXT, core_pnl REAL, hedge_pnl REAL, net_pnl REAL,
    core_gross_prev REAL, hedge_gross_prev REAL, source TEXT,
    PRIMARY KEY (date, strategy));
CREATE TABLE IF NOT EXISTS news_seen (
    id TEXT PRIMARY KEY, ticker TEXT, date TEXT, payload TEXT);
"""


def _ts(d) -> pd.Timestamp:
    return pd.Timestamp(d).normalize()


def _close_on(usd_close: pd.DataFrame, d) -> pd.Series:
    """USD closes on date d, or the last available before it."""
    sub = usd_close.loc[:_ts(d)]
    return sub.iloc[-1] if len(sub) else pd.Series(dtype=float)


def daily_pnl(holdings: pd.DataFrame, usd_close: pd.DataFrame, prev_day, day) -> list[dict]:
    """Per-strategy core/hedge P&L for `day`, from `holdings` held at `prev_day`'s close."""
    p0, p1 = _close_on(usd_close, prev_day), _close_on(usd_close, day)
    out = []
    for strat, g in holdings.groupby("strategy", sort=True):
        res = {"strategy": strat, "core_pnl": 0.0, "hedge_pnl": 0.0,
               "core_gross_prev": 0.0, "hedge_gross_prev": 0.0}
        for h in g.to_dict("records"):
            a, b = p0.get(h["ticker"]), p1.get(h["ticker"])
            if pd.isna(a) or pd.isna(b):
                continue
            leg = "hedge" if h["role"] == "Hedge" else "core"
            res[f"{leg}_pnl"] += h["qty"] * (b - a)
            res[f"{leg}_gross_prev"] += abs(h["qty"] * a)
        res["net_pnl"] = res["core_pnl"] + res["hedge_pnl"]
        out.append(res)
    return out


class History:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # -- positions -----------------------------------------------------------
    def last_position_date(self, before: date) -> date | None:
        row = self.db.execute("SELECT MAX(date) FROM positions_eod WHERE date < ?",
                              (before.isoformat(),)).fetchone()
        return date.fromisoformat(row[0]) if row and row[0] else None

    def positions_on(self, d: date) -> pd.DataFrame:
        return pd.read_sql_query("SELECT strategy, ticker, role, qty FROM positions_eod WHERE date = ?",
                                 self.db, params=(d.isoformat(),))

    def write_positions(self, d: date, holdings: pd.DataFrame, usd_close: pd.DataFrame) -> None:
        px = _close_on(usd_close, d)
        self.db.execute("DELETE FROM positions_eod WHERE date = ?", (d.isoformat(),))
        g = holdings.groupby(["strategy", "ticker", "role"], as_index=False)["qty"].sum()
        self.db.executemany(
            "INSERT INTO positions_eod VALUES (?,?,?,?,?,?,?)",
            [(d.isoformat(), r.strategy, r.ticker, r.role, float(r.qty),
              None if pd.isna(px.get(r.ticker)) else float(px.get(r.ticker)),
              None if pd.isna(px.get(r.ticker)) else float(r.qty * px.get(r.ticker)))
             for r in g.itertuples()])

    # -- daily P&L -------------------------------------------------------------
    def write_daily(self, d: date, rows: list[dict], source: str) -> None:
        self.db.execute("DELETE FROM strategy_daily WHERE date = ?", (d.isoformat(),))
        self.db.executemany(
            "INSERT INTO strategy_daily VALUES (?,?,?,?,?,?,?,?)",
            [(d.isoformat(), r["strategy"], r["core_pnl"], r["hedge_pnl"], r["net_pnl"],
              r["core_gross_prev"], r["hedge_gross_prev"], source) for r in rows])

    def update(self, today: date, positions: pd.DataFrame, usd_close: pd.DataFrame) -> dict:
        """Record today's positions and P&L, filling any trading days missed since the last run.
        `positions` has strategy/ticker/role/quantity; `usd_close` must include today's row."""
        current = positions.rename(columns={"quantity": "qty"})[["strategy", "ticker", "role", "qty"]]
        trading = [ts.date() for ts in usd_close.index if ts.date() <= today]
        last = self.last_position_date(today)
        stats = {"gapfill": 0, "live": 0}
        if last is not None:
            holdings, prev = self.positions_on(last), last
            for d in [d for d in trading if last < d < today]:
                self.write_daily(d, daily_pnl(holdings, usd_close, prev, d), "gapfill")
                self.write_positions(d, holdings, usd_close)
                prev, stats["gapfill"] = d, stats["gapfill"] + 1
            if today in trading:
                self.write_daily(today, daily_pnl(holdings, usd_close, prev, today), "live")
                stats["live"] = 1
        if today in trading:
            self.write_positions(today, current, usd_close)
        self.db.commit()
        return stats

    def backfill(self, today: date, positions: pd.DataFrame, usd_close: pd.DataFrame, days: int) -> int:
        """Seed history before the first real record using *current* positions (source=backcast)."""
        current = positions.rename(columns={"quantity": "qty"})[["strategy", "ticker", "role", "qty"]]
        self.db.execute("DELETE FROM strategy_daily WHERE source = 'backcast'")
        row = self.db.execute("SELECT MIN(date) FROM strategy_daily").fetchone()
        first_real = date.fromisoformat(row[0]) if row and row[0] else today
        trading = [ts.date() for ts in usd_close.index if ts.date() < first_real]
        trading = trading[-(days + 1):]
        for prev, d in zip(trading, trading[1:]):
            self.write_daily(d, daily_pnl(current, usd_close, prev, d), "backcast")
        self.db.commit()
        return max(0, len(trading) - 1)

    def daily(self) -> pd.DataFrame:
        df = pd.read_sql_query("SELECT * FROM strategy_daily ORDER BY date", self.db)
        df["date"] = pd.to_datetime(df["date"])
        return df

    # -- news cache (MOPS only publishes 'today', so we keep what we've seen) --
    def remember_news(self, items: list[dict]) -> None:
        import json
        self.db.executemany("INSERT OR IGNORE INTO news_seen VALUES (?,?,?,?)",
                            [(i["id"], i["ticker"], i["date"], json.dumps(i)) for i in items])
        self.db.commit()

    def recent_news(self, since: date) -> list[dict]:
        import json
        rows = self.db.execute("SELECT payload FROM news_seen WHERE date >= ?", (since.isoformat(),))
        return [json.loads(r[0]) for r in rows]


# --------------------------------------------------------------------------
# Summaries for the page
# --------------------------------------------------------------------------
def _period(df: pd.DataFrame) -> dict:
    core, hedge = float(df["core_pnl"].sum()), float(df["hedge_pnl"].sum())
    return {"core": core, "hedge": hedge, "net": core + hedge,
            "offset": (-hedge / core) if core else None}


def _ret(pnl, gross):
    return float(pnl / gross) if gross else None


def summarize(daily: pd.DataFrame, today: date, keep_days: int = 20) -> dict:
    """Per strategy (and 'All strategies'): period P&L, monthly table, recent days, hit rate."""
    if daily.empty:
        return {"strategies": [], "by_strategy": {}}
    out = {}
    keys = ["All strategies"] + sorted(daily["strategy"].unique())
    for key in keys:
        d = daily if key == "All strategies" else daily[daily["strategy"] == key]
        g = (d.groupby("date")
             .agg(core_pnl=("core_pnl", "sum"), hedge_pnl=("hedge_pnl", "sum"),
                  core_gross_prev=("core_gross_prev", "sum"), hedge_gross_prev=("hedge_gross_prev", "sum"),
                  source=("source", lambda s: "backcast" if (s == "backcast").all() else
                          ("live" if (s == "live").any() else s.iloc[0])))
             .sort_index())
        g["net_pnl"] = g["core_pnl"] + g["hedge_pnl"]
        last = g.index.max()
        t = pd.Timestamp(today)
        q_start = pd.Timestamp(t.year, 3 * ((t.month - 1) // 3) + 1, 1)
        periods = {
            "day": _period(g.loc[[last]]) | {"date": last.strftime("%Y-%m-%d")},
            "mtd": _period(g[g.index >= pd.Timestamp(t.year, t.month, 1)]),
            "qtd": _period(g[g.index >= q_start]),
            "ytd": _period(g[g.index >= pd.Timestamp(t.year, 1, 1)]),
        }
        g["core_ret"] = [_ret(p, gr) for p, gr in zip(g["core_pnl"], g["core_gross_prev"])]
        g["hedge_ret"] = [_ret(p, gr) for p, gr in zip(g["hedge_pnl"], g["hedge_gross_prev"])]

        monthly = []
        for m, mg in g.groupby(g.index.to_period("M")):
            per = _period(mg)
            monthly.append(per | {
                "month": str(m),
                "core_ret": float(mg["core_ret"].fillna(0).sum()),
                "hedge_ret": float(mg["hedge_ret"].fillna(0).sum()),
                "days": int(len(mg)),
                "backcast_days": int((mg["source"] == "backcast").sum()),
            })

        def hit(sub):
            down = sub[sub["core_pnl"] < 0]
            return {"rate": float((down["hedge_pnl"] > 0).mean()) if len(down) else None, "n": int(len(down))}

        recent = g.iloc[-keep_days:][::-1]
        worst = g.nsmallest(5, "core_pnl")
        cum = g[["core_pnl", "hedge_pnl", "net_pnl"]].cumsum()
        out[key] = {
            "periods": periods,
            "monthly": monthly[::-1],
            "recent": [{"date": i.strftime("%Y-%m-%d"), "core": r.core_pnl, "hedge": r.hedge_pnl,
                        "net": r.net_pnl, "core_ret": r.core_ret, "hedge_ret": r.hedge_ret,
                        "offset": (-r.hedge_pnl / r.core_pnl) if r.core_pnl else None,
                        "source": r.source} for i, r in recent.iterrows()],
            "worst_core_days": [{"date": i.strftime("%Y-%m-%d"), "core": r.core_pnl, "hedge": r.hedge_pnl,
                                 "offset": (-r.hedge_pnl / r.core_pnl) if r.core_pnl else None,
                                 "source": r.source} for i, r in worst.iterrows()],
            "hit_rate": {"real": hit(g[g["source"] != "backcast"]), "all": hit(g)},
            "cumulative": [[i.strftime("%Y-%m-%d"), round(c.core_pnl), round(c.hedge_pnl), round(c.net_pnl),
                            g.at[i, "source"]] for i, c in cum.iterrows()],
            "first_real_date": (g.index[g["source"] != "backcast"].min().strftime("%Y-%m-%d")
                                if (g["source"] != "backcast").any() else None),
        }
    return {"strategies": keys, "by_strategy": out}
