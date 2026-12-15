"""One-time check, on the desktop, that every Bloomberg field the dashboard uses resolves.

    python -m pm_dashboard.check_bbg                         # NVDA US Equity and 2330 TT Equity
    python -m pm_dashboard.check_bbg "MU US Equity" "SOX Index"

Prints each field, a sample of broker actions (with the raw action codes), five days of
history, and writes link_test.html with candidate Terminal link formats to click.
Paste the printed output back to Claude if anything shows MISSING.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

from pm_dashboard.bbg import Blpapi, BloombergError
from pm_dashboard.refresh import REF_FIELDS

LINK_CANDIDATES = [
    "bbg://securities/{ticker}%20{fn}",
    "bloomberg://securities/{ticker}/{fn}",
    "https://blinks.bloomberg.com/securities/{ticker}/{fn}",
]


def main(argv: list[str] | None = None) -> int:
    tickers = (argv if argv is not None else sys.argv[1:]) or ["NVDA US Equity", "2330 TT Equity"]
    try:
        b = Blpapi()
    except BloombergError as e:
        print(f"FAILED to connect: {e}")
        return 1
    ok = True
    try:
        print("== Reference fields ==")
        ref = b.bdp(tickers, REF_FIELDS)
        for t in tickers:
            for f in REF_FIELDS:
                v = ref.get(t, {}).get(f)
                ok &= v is not None
                print(f"{t:22} {f:22} {v if v is not None else 'MISSING'}")
        for period in ("1BF", "2BF"):
            st = b.bdp(tickers, ["BEST_EPS"], {"BEST_FPERIOD_OVERRIDE": period})
            for t in tickers:
                print(f"{t:22} BEST_EPS ({period})       {st.get(t, {}).get('BEST_EPS', 'MISSING')}")

        print("\n== Broker actions (BEST_ANALYST_RECS_BULK), first 5 rows ==")
        rows = b.bds(tickers[0], "BEST_ANALYST_RECS_BULK")
        if not rows:
            ok = False
            print("MISSING: no rows")
        else:
            print("columns:", list(rows[0].keys()))
            for r in rows[:5]:
                print("  ", r)
            codes = sorted({str(v) for r in rows for k, v in r.items() if "action" in k.lower()})
            print("distinct action codes:", codes)

        print("\n== History (last 5 days) ==")
        print(b.bdh(tickers, "PX_LAST", date.today() - timedelta(days=8), date.today()).tail())
    finally:
        b.close()

    out = Path(__file__).with_name("link_test.html")
    t = tickers[0]
    links = "\n".join(
        f'<li><a href="{fmt.replace("{ticker}", quote(t)).replace("{fn}", "ANR")}">{fmt}</a></li>'
        for fmt in LINK_CANDIDATES)
    out.write_text(f"<!DOCTYPE html><meta charset=utf-8><title>Bloomberg link test</title>"
                   f"<p>Click each link. Put the format that opens {t} ANR in your Terminal into "
                   f"config.yaml as bloomberg.link_format.</p><ul>{links}</ul>", encoding="utf-8")
    print(f"\nOpen {out} and click each link to find the format your Terminal opens.")
    print("\nRESULT:", "all fields resolved" if ok else "some fields are MISSING (paste this output back)")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
