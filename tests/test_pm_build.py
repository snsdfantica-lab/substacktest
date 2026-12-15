"""End-to-end build with fake Bloomberg, workbook parsing, news parsing and rendering."""

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from pm_dashboard import news, render
from pm_dashboard.bbg import FakeBloomberg
from pm_dashboard.history import History
from pm_dashboard.make_template import FULL, HEADERS, write
from pm_dashboard.refresh import build
from pm_dashboard.workbook import WorkbookError, read_inputs

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 15)   # a Tuesday


def cfg_for(tmp_path):
    wb = write(tmp_path / "book.xlsx", FULL)
    return {"workbook": str(wb), "output_dir": str(tmp_path / "out"), "upcoming_earnings_days": 30}


def test_workbook_reads_template_and_custom_headers(tmp_path):
    inp = read_inputs(write(tmp_path / "b.xlsx", FULL))
    assert len(inp.coverage) == 15 and set(inp.positions["role"]) == {"Core", "Hedge"}
    # a user's own headers, mapped through config
    df = pd.DataFrame({"Strat": ["S"], "BBG": ["NVDA US Equity"], "Shares": [10], "Leg": ["hedge"]})
    path = tmp_path / "custom.xlsx"
    with pd.ExcelWriter(path) as xw:
        pd.DataFrame({"BBG": ["NVDA US Equity"]}).to_excel(xw, sheet_name="Cov", index=False)
        df.to_excel(xw, sheet_name="Pos", index=False)
        pd.DataFrame({"Strat": ["S"], "Index": ["SOX Index"]}).to_excel(xw, sheet_name="Str", index=False)
    inp = read_inputs(path, {"coverage": "Cov", "positions": "Pos", "strategies": "Str"},
                      {"coverage": {"ticker": "BBG"},
                       "positions": {"strategy": "Strat", "ticker": "BBG", "quantity": "Shares", "role": "Leg"},
                       "strategies": {"strategy": "Strat", "benchmark": "Index"}})
    assert inp.positions.iloc[0]["role"] == "Hedge" and inp.coverage.iloc[0]["target_basis"] == "FY2"


def test_workbook_errors_are_clear(tmp_path):
    with pytest.raises(WorkbookError, match="not found"):
        read_inputs(tmp_path / "nope.xlsx")
    bad = dict(FULL, strategies=[("Other", "SOX Index")])
    with pytest.raises(WorkbookError, match="no benchmark"):
        read_inputs(write(tmp_path / "b.xlsx", bad))


def test_end_to_end_build_and_render(tmp_path):
    cfg = cfg_for(tmp_path)
    hist = History(tmp_path / "h.sqlite")
    data = build(cfg, FakeBloomberg(TODAY), TODAY, hist, backfill_days=60, fetch_news=False, simulate_days=10)
    assert len(data["coverage"]) == 15 and len(data["strategies"]) == 4
    s = {x["strategy"]: x for x in data["strategies"]}
    assert 0 < s["AI Compute"]["hedge_ratio"] < 1
    assert s["Asia Foundry"]["benchmark"] == "TWSE Index"
    tw = next(p for p in data["positions"] if p["ticker"] == "2330 TT Equity")
    assert tw["notional_usd"] == pytest.approx(250000 * 1050 / 32.5)      # TWD converted to USD
    perf = data["performance"]["by_strategy"]["All strategies"]
    sources = {r[4] for r in perf["cumulative"]}
    assert sources == {"backcast", "live"}
    assert data["warnings"] == []
    out = render.write(tmp_path / "out" / "dashboard.html", data)
    html = out.read_text()
    assert "/*__DATA__*/" not in html and "AI Compute" in html
    payload = html.split('type="application/json">', 1)[1].split("</script>", 1)[0]
    assert json.loads(payload)["today"] == "2026-12-15"


def test_render_escapes_script_breakers():
    html = render.to_html({"x": "</script><script>alert(1)</script>", "n": float("nan")})
    assert "</script><script>alert" not in html
    assert '"n": null' in html or '"n":null' in html


def test_parse_mops_fixture():
    rows = json.loads((FIX / "mops_sample.json").read_text())
    code = rows[0]["公司代號"]
    out = news.parse_mops(rows, [f"{code} TT Equity", "2330 TT Equity"])
    assert out and out[0]["ticker"] == f"{code} TT Equity" and out[0]["date"].startswith("2026-")
    assert news.roc_to_iso("1151214") == "2026-12-14"


def test_parse_sec_fixture():
    sub = json.loads((FIX / "sec_submissions_sample.json").read_text())
    out = news.parse_sec_filings("NVDA US Equity", 1045810, sub, date(2026, 1, 1))
    assert out and all(i["title"].split(":")[0] in news.SEC_FORMS for i in out)   # Form 4s dropped
    assert all(i["url"].startswith("https://www.sec.gov/Archives/edgar/data/1045810/") for i in out)


def test_digest_matching(tmp_path):
    p = tmp_path / "Chipstrat" / "a.json"
    p.parent.mkdir()
    p.write_text(json.dumps({"author": "Chipstrat", "title": "HBM", "url": "https://x/a",
                             "published_at": "2026-12-14T00:00:00", "summary": "Long **MU**; AMDX is unrelated"}))
    out = news.digest_news(tmp_path, ["MU US Equity", "AMD US Equity"], date(2026, 12, 8))
    assert [i["ticker"] for i in out] == ["MU US Equity"]


def test_news_source_failure_is_reported_not_raised():
    by, errors = news.collect(["NVDA US Equity"], {"sec_user_agent": "", "twse_mops": False}, TODAY)
    assert by == {} and errors and "sec_user_agent" in errors[0]
