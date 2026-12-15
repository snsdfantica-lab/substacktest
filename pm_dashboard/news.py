"""News flow from sources the dashboard may legally pull.

Bloomberg's Desktop API does not deliver news headlines to other applications, so
Bloomberg news is reached by a link (CN) on each ticker. The in-page list comes from:
    SEC EDGAR   filings by US-listed names and ADRs (8-K, 6-K, 10-Q, ...)
    TWSE MOPS   material announcements by Taiwan-listed names (重大訊息)
    Substack    the Semis Substack Digest's cached notes that mention the ticker

Each source is independent: one failing never stops the refresh.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from datetime import date, timedelta
from pathlib import Path

import requests

log = logging.getLogger(__name__)
TIMEOUT = 15

SEC_FORMS = {"8-K", "8-K/A", "6-K", "6-K/A", "10-Q", "10-K", "20-F", "SC 13D", "SC 13D/A", "S-1", "S-3"}
EIGHT_K_ITEMS = {
    "1.01": "Material agreement", "1.02": "Agreement terminated", "2.01": "Acquisition or disposal",
    "2.02": "Results of operations", "2.05": "Restructuring costs", "2.06": "Impairment",
    "3.02": "Unregistered share sale", "5.02": "Director/officer change", "5.07": "Shareholder vote",
    "7.01": "Reg FD disclosure", "8.01": "Other events",
}


def base_ticker(bbg: str) -> tuple[str, str]:
    """'NVDA US Equity' -> ('NVDA', 'US'); '2330 TT Equity' -> ('2330', 'TT')."""
    parts = bbg.split()
    return (parts[0].upper(), parts[1].upper() if len(parts) > 2 else "")


def roc_to_iso(roc: str) -> str | None:
    """Taiwan ROC date '1151214' -> '2026-12-14'."""
    roc = (roc or "").strip()
    if len(roc) < 7 or not roc.isdigit():
        return None
    return f"{int(roc[:-4]) + 1911:04d}-{roc[-4:-2]}-{roc[-2:]}"


# --------------------------------------------------------------------------
# SEC EDGAR
# --------------------------------------------------------------------------
def _sec_get(url: str, ua: str):
    r = requests.get(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"}, timeout=TIMEOUT)
    r.raise_for_status()
    time.sleep(0.15)                                 # SEC asks for <= 10 requests/second
    return r.json()


def cik_map(ua: str, cache: Path | None) -> dict[str, int]:
    if cache and cache.exists() and time.time() - cache.stat().st_mtime < 7 * 86400:
        return json.loads(cache.read_text())
    data = _sec_get("https://www.sec.gov/files/company_tickers.json", ua)
    m = {row["ticker"].upper(): int(row["cik_str"]) for row in data.values()}
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(m))
    return m


def parse_sec_filings(bbg_ticker: str, cik: int, submissions: dict, since: date) -> list[dict]:
    r = submissions.get("filings", {}).get("recent", {})
    out = []
    for i, form in enumerate(r.get("form", [])):
        filed = r["filingDate"][i]
        if form not in SEC_FORMS or filed < since.isoformat():
            continue
        acc = r["accessionNumber"][i]
        doc = r.get("primaryDocument", [""] * (i + 1))[i]
        desc = r.get("primaryDocDescription", [""] * (i + 1))[i] or ""
        items = [x.strip() for x in (r.get("items", [""] * (i + 1))[i] or "").split(",") if x.strip()]
        labels = [EIGHT_K_ITEMS[x] for x in items if x in EIGHT_K_ITEMS]
        title = f"{form}: {', '.join(labels)}" if labels else (f"{form}: {desc}" if desc and desc != form else form)
        out.append({
            "id": f"sec:{acc}", "ticker": bbg_ticker, "date": filed, "source": "SEC",
            "title": title,
            "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}",
        })
    return out


def sec_news(tickers: list[str], since: date, ua: str, cache_dir: Path | None) -> list[dict]:
    if not ua.strip():
        raise ValueError("news.sec_user_agent is blank in config.yaml (SEC requires a name and email)")
    us = [t for t in tickers if base_ticker(t)[1] == "US"]
    if not us:
        return []
    ciks = cik_map(ua, cache_dir / "sec_cik_map.json" if cache_dir else None)
    out = []
    for t in us:
        cik = ciks.get(base_ticker(t)[0])
        if not cik:
            continue
        try:
            sub = _sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua)
            out += parse_sec_filings(t, cik, sub, since)
        except requests.RequestException as e:
            log.warning("SEC filings for %s failed: %s", t, e)
    return out


# --------------------------------------------------------------------------
# TWSE MOPS
# --------------------------------------------------------------------------
MOPS_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"   # today's material announcements


def _field(row: dict, name: str) -> str:
    for k, v in row.items():           # some keys carry stray spaces, e.g. "主旨 "
        if k.strip() == name:
            return str(v or "").strip()
    return ""


def parse_mops(rows: list[dict], tickers: list[str]) -> list[dict]:
    by_code = {base_ticker(t)[0]: t for t in tickers if base_ticker(t)[1] in ("TT", "TW")}
    out = []
    for row in rows:
        code = _field(row, "公司代號")
        if code not in by_code:
            continue
        day = roc_to_iso(_field(row, "發言日期"))
        subject = html.unescape(_field(row, "主旨"))
        if not day or not subject:
            continue
        tm = _field(row, "發言時間").zfill(6)
        out.append({
            "id": f"mops:{code}:{day}:{tm}:{subject[:40]}", "ticker": by_code[code], "date": day,
            "source": "MOPS", "title": subject,
            "url": "https://mops.twse.com.tw/mops/#/web/t05sr01_1",
        })
    return out


def mops_news(tickers: list[str]) -> list[dict]:
    if not any(base_ticker(t)[1] in ("TT", "TW") for t in tickers):
        return []
    r = requests.get(MOPS_URL, timeout=TIMEOUT, headers={"Accept": "application/json"})
    r.raise_for_status()
    return parse_mops(r.json(), tickers)


# --------------------------------------------------------------------------
# Substack digest cache
# --------------------------------------------------------------------------
def digest_news(cache_dir: Path, tickers: list[str], since: date) -> list[dict]:
    pats = {t: re.compile(rf"(?<![A-Za-z0-9]){re.escape(base_ticker(t)[0])}(?![A-Za-z0-9])")
            for t in tickers if base_ticker(t)[1] == "US"}
    out = []
    for p in Path(cache_dir).glob("**/*.json"):
        try:
            row = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        day = (row.get("published_at") or "")[:10]
        if day < since.isoformat():
            continue
        text = f"{row.get('title', '')}\n{row.get('summary', '')}"
        for t, pat in pats.items():
            if pat.search(text):
                out.append({"id": f"digest:{row.get('url')}:{t}", "ticker": t, "date": day,
                            "source": "Substack digest",
                            "title": f"{row.get('author', '')}: {row.get('title', '')}",
                            "url": row.get("url", "")})
    return out


# --------------------------------------------------------------------------
def collect(tickers: list[str], cfg: dict, today: date, history=None,
            cache_dir: Path | None = None) -> tuple[dict[str, list], list[str]]:
    """Return ({ticker: [items newest first]}, [errors to show on the page])."""
    days = int(cfg.get("lookback_days", 7))
    since = today - timedelta(days=days)
    items, errors = [], []
    sources = [("SEC EDGAR", lambda: sec_news(tickers, since, cfg.get("sec_user_agent", ""), cache_dir))]
    if cfg.get("twse_mops", True):
        sources.append(("TWSE MOPS", lambda: mops_news(tickers)))
    if cfg.get("digest_cache_dir"):
        sources.append(("Substack digest", lambda: digest_news(Path(cfg["digest_cache_dir"]), tickers, since)))
    for name, fn in sources:
        try:
            items += fn()
        except Exception as e:  # noqa: BLE001 - one bad source must not stop the refresh
            log.warning("news source %s failed: %s", name, e)
            errors.append(f"{name}: {e}")
    if history is not None:
        history.remember_news(items)
        items = history.recent_news(since)
    by_ticker: dict[str, list] = {}
    seen = set()
    for it in sorted(items, key=lambda i: i["date"], reverse=True):
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        by_ticker.setdefault(it["ticker"], []).append(it)
    return by_ticker, errors
