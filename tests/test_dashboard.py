"""Dashboard build tests. No secrets or network needed: pytest tests/"""

import json
from datetime import datetime, timedelta, timezone

from src import dashboard

NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)

SUMMARY = """### TL;DR
TSMC CoWoS capacity doubles. Bullish for packaging.

### Long-side read-throughs
- **TSM** — more CoWoS. Conviction: high.

### Short-side read-throughs
- **INTC** — losing packaging share.

### Cited passages
- <script>alert(1)</script> [bad](javascript:alert(1)) — author
"""


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))


def _setup(tmp_path):
    cache, digests = tmp_path / "cache", tmp_path / "digests"
    _write(cache / "Chipstrat" / "new.json", {
        "author": "Chipstrat", "title": "CoWoS", "url": "https://x.com/a",
        "published_at": (NOW - timedelta(days=1)).isoformat(), "summary": SUMMARY,
    })
    _write(cache / "Chipstrat" / "old.json", {
        "author": "Chipstrat", "title": "Old", "url": "https://x.com/b",
        "published_at": (NOW - timedelta(days=90)).isoformat(), "summary": SUMMARY,
    })
    _write(digests / "a.json", {"created_at": (NOW - timedelta(days=2)).isoformat(),
                                "synthesis": "old view", "article_urls": []})
    _write(digests / "b.json", {"created_at": (NOW - timedelta(hours=3)).isoformat(),
                                "synthesis": "**new view**", "article_urls": ["u1", "u2"]})
    return cache, digests


def test_build_site(tmp_path):
    cache, digests = _setup(tmp_path)
    out = tmp_path / "site"
    data = dashboard.build_site(out, days=30, cache_dir=cache, digests_dir=digests, now=NOW)

    assert (out / "index.html").exists()
    assert json.loads((out / "data.json").read_text()) == data
    assert [a["title"] for a in data["articles"]] == ["CoWoS"]       # 90-day-old post dropped
    art = data["articles"][0]
    assert {"TSM", "INTC"} <= set(art["tickers"])
    assert "CoWoS capacity doubles" in art["tldr_html"]
    assert data["latest_synthesis"]["html"] == "<p><strong>new view</strong></p>"
    assert data["latest_synthesis"]["article_count"] == 2
    assert data["stats"]["articles_7d"] == 1


def test_scraped_html_is_sanitized(tmp_path):
    cache, digests = _setup(tmp_path)
    data = dashboard.build_data(30, cache, digests, now=NOW)
    html = data["articles"][0]["summary_html"]
    assert "<script" not in html
    assert "javascript:" not in html


def test_empty_state(tmp_path):
    data = dashboard.build_data(30, tmp_path / "none", tmp_path / "none2", now=NOW)
    assert data["articles"] == [] and data["latest_synthesis"] is None
