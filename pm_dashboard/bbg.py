"""Bloomberg access behind one small interface.

    Blpapi         the real thing: Desktop API on a logged-in Terminal (localhost:8194)
    FakeBloomberg  deterministic made-up data, for tests and the preview

Both offer:
    bdp(tickers, fields, overrides) -> {ticker: {field: value}}
    bdh(tickers, field, start, end) -> DataFrame (index: dates, columns: tickers)
    bds(ticker, field)              -> [ {column: value}, ... ]
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)


class BloombergError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Real Bloomberg (Desktop API)
# --------------------------------------------------------------------------
class Blpapi:
    BATCH = 50

    def __init__(self, host: str = "localhost", port: int = 8194, timeout_ms: int = 30000):
        try:
            import blpapi  # noqa: F401
        except ImportError as e:
            raise BloombergError("blpapi is not installed; see SETUP.md") from e
        import blpapi
        self._b = blpapi
        self.timeout_ms = timeout_ms
        opts = blpapi.SessionOptions()
        opts.setServerHost(host)
        opts.setServerPort(port)
        self.session = blpapi.Session(opts)
        if not self.session.start():
            raise BloombergError(f"could not connect to Bloomberg at {host}:{port}: is the Terminal logged in?")
        if not self.session.openService("//blp/refdata"):
            raise BloombergError("could not open //blp/refdata")
        self.svc = self.session.getService("//blp/refdata")

    def close(self) -> None:
        try:
            self.session.stop()
        except Exception:  # pragma: no cover
            pass

    # -- plumbing ----------------------------------------------------------
    def _send(self, req):
        self.session.sendRequest(req)
        msgs = []
        while True:
            ev = self.session.nextEvent(self.timeout_ms)
            et = ev.eventType()
            if et == self._b.Event.TIMEOUT:
                raise BloombergError("Bloomberg request timed out")
            for msg in ev:
                if msg.hasElement("responseError"):
                    raise BloombergError(str(msg.getElement("responseError")))
                msgs.append(msg)
            if et == self._b.Event.RESPONSE:
                return msgs

    @staticmethod
    def _value(el):
        """Scalar element -> python value; bulk (array of sequences) -> list of dicts."""
        if el.isArray():
            rows = []
            for i in range(el.numValues()):
                row = el.getValueAsElement(i)
                rows.append({str(sub.name()): (sub.getValue() if not sub.isNull() else None)
                             for sub in row.elements()})
            return rows
        return None if el.isNull() else el.getValue()

    def _ref_request(self, tickers, fields, overrides):
        req = self.svc.createRequest("ReferenceDataRequest")
        for t in tickers:
            req.getElement("securities").appendValue(t)
        for f in fields:
            req.getElement("fields").appendValue(f)
        if overrides:
            ov = req.getElement("overrides")
            for k, v in overrides.items():
                o = ov.appendElement()
                o.setElement("fieldId", k)
                o.setElement("value", str(v))
        return req

    # -- public ------------------------------------------------------------
    def bdp(self, tickers, fields, overrides=None) -> dict[str, dict]:
        out: dict[str, dict] = {}
        tickers = list(dict.fromkeys(tickers))
        for i in range(0, len(tickers), self.BATCH):
            req = self._ref_request(tickers[i:i + self.BATCH], fields, overrides)
            for msg in self._send(req):
                if not msg.hasElement("securityData"):
                    continue
                arr = msg.getElement("securityData")
                for j in range(arr.numValues()):
                    sd = arr.getValueAsElement(j)
                    sec = sd.getElementAsString("security")
                    row = out.setdefault(sec, {})
                    if sd.hasElement("securityError"):
                        log.warning("bloomberg: %s: %s", sec, sd.getElement("securityError"))
                        continue
                    fd = sd.getElement("fieldData")
                    for f in fields:
                        row[f] = self._value(fd.getElement(f)) if fd.hasElement(f) else None
        return out

    def bds(self, ticker, field, overrides=None) -> list[dict]:
        return self.bdp([ticker], [field], overrides).get(ticker, {}).get(field) or []

    def bdh(self, tickers, field, start: date, end: date) -> pd.DataFrame:
        series = {}
        tickers = list(dict.fromkeys(tickers))
        for i in range(0, len(tickers), self.BATCH):
            req = self.svc.createRequest("HistoricalDataRequest")
            for t in tickers[i:i + self.BATCH]:
                req.getElement("securities").appendValue(t)
            req.getElement("fields").appendValue(field)
            req.set("startDate", start.strftime("%Y%m%d"))
            req.set("endDate", end.strftime("%Y%m%d"))
            req.set("periodicitySelection", "DAILY")
            for msg in self._send(req):
                if not msg.hasElement("securityData"):
                    continue
                sd = msg.getElement("securityData")
                sec = sd.getElementAsString("security")
                if sd.hasElement("securityError"):
                    log.warning("bloomberg history: %s: %s", sec, sd.getElement("securityError"))
                    continue
                fd = sd.getElement("fieldData")
                pts = {}
                for k in range(fd.numValues()):
                    row = fd.getValueAsElement(k)
                    if row.hasElement(field):
                        d = row.getElementAsDatetime("date")
                        pts[pd.Timestamp(d.year, d.month, d.day)] = row.getElementAsFloat(field)
                series[sec] = pd.Series(pts, dtype=float)
        return pd.DataFrame(series).sort_index()


# --------------------------------------------------------------------------
# Fake Bloomberg
# --------------------------------------------------------------------------
def _seed(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


class FakeBloomberg:
    """Deterministic made-up market data shaped like Bloomberg's responses."""

    FIRMS = ["Morgan Stanley", "Goldman Sachs", "JPMorgan", "BofA", "UBS", "Citi",
             "Bernstein", "Jefferies", "Mizuho", "KeyBanc"]

    def __init__(self, today: date | None = None, days: int = 420):
        from pm_dashboard import sample
        self.today = today or date.today()
        self.market = sample.MARKET
        self.internal = {row[0]: row for row in sample.COVERAGE}
        self.names = {row[0]: row[1] for row in sample.COVERAGE}
        dates = pd.bdate_range(self.today - timedelta(days=days), self.today)
        rng = np.random.default_rng(7)
        factor = rng.normal(0.0008, 0.018, len(dates))
        px = {}
        for t, (p0, _ccy, beta, vol) in self.market.items():
            r = np.random.default_rng(_seed(t)).normal(0.0002, vol, len(dates))
            path = p0 * np.exp(np.cumsum(beta * factor + r))
            px[t] = path / path[-1] * p0           # end at the configured price
        self.prices = pd.DataFrame(px, index=dates)

    def _px(self, t):
        if t not in self.prices:
            raise BloombergError(f"unknown security {t}")
        return self.prices[t]

    def bdp(self, tickers, fields, overrides=None) -> dict[str, dict]:
        out = {}
        period = (overrides or {}).get("BEST_FPERIOD_OVERRIDE", "1BF")
        for t in dict.fromkeys(tickers):
            row = {}
            s = self.prices.get(t)
            for f in fields:
                v = None
                if s is not None:
                    last, prev = float(s.iloc[-1]), float(s.iloc[-2])
                    eps = self.internal.get(t)
                    street = None
                    if eps:
                        base = eps[4] if period == "1BF" else eps[5]
                        street = round(base * (1 + ((_seed(t, period) % 21) - 10) / 100), 2)
                    v = {
                        "PX_LAST": last,
                        "CHG_PCT_1D": (last / prev - 1) * 100,
                        "CRNCY": self.market[t][1],
                        "NAME": self.names.get(t, t.split()[0]),
                        "BEST_EPS": street,
                        "BEST_PE_RATIO": last / street if street else None,
                        "BEST_TARGET_PRICE": last * (1 + (_seed(t, "tp") % 30) / 100) if eps else None,
                        "EXPECTED_REPORT_DT": (self.today + timedelta(days=2 + _seed(t, "ern") % 70)) if eps else None,
                    }.get(f)
                row[f] = v
            out[t] = row
        return out

    def bds(self, ticker, field, overrides=None) -> list[dict]:
        if field != "BEST_ANALYST_RECS_BULK" or ticker not in self.internal:
            return []
        rng = np.random.default_rng(_seed(ticker, "recs"))
        last = float(self.prices[ticker].iloc[-1])
        rows = []
        for i, firm in enumerate(self.FIRMS):
            action = rng.choice(["maintain"] * 6 + ["upgrade", "downgrade", "new", "maintain"])
            rec = rng.choice({"upgrade": ["buy", "overweight"], "downgrade": ["hold", "neutral", "underweight"]}
                             .get(action, ["buy", "overweight", "hold", "neutral", "underweight"]))
            days_ago = int(rng.integers(0, 120))
            rows.append({
                "Firm Name": firm, "Analyst": f"Analyst {i + 1}",
                "Recommendation": rec, "Rating": {"buy": 5, "overweight": 5, "hold": 3,
                                                  "neutral": 3, "underweight": 1}[rec],
                "Action Code": action, "Target Price": round(last * rng.uniform(0.8, 1.4), 2),
                "Period": "12M", "Date": self.today - timedelta(days=days_ago),
            })
        return rows

    def bdh(self, tickers, field, start: date, end: date) -> pd.DataFrame:
        cols = [t for t in dict.fromkeys(tickers) if t in self.prices]
        df = self.prices.loc[pd.Timestamp(start):pd.Timestamp(end), cols]
        return df.copy()

    def close(self) -> None:
        pass


def as_date(v) -> date | None:
    """Bloomberg date-ish value -> date."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return pd.Timestamp(v).date()
    except (ValueError, TypeError):
        return None
