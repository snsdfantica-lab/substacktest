"""Build the static dashboard served by GitHub Pages.

Reads what the digest pipeline already saves on disk:
  state/cache/<author>/*.json   one file per summarized article
  state/digests/*.json          one file per run's cross-article synthesis

and writes:
  site/index.html   the page (copied from dashboard_template.html)
  site/data.json    the data the page shows; the page re-reads it every few
                    minutes, so an open tab picks up a new deploy by itself.

Run:
    python -m src.dashboard            # last 30 days
    python -m src.dashboard --days 90
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import markdown as md
import nh3
from dateutil import parser as dtparser

from src import state
from src.notion_sink import _extract_tickers, _infer_tone

log = logging.getLogger("dashboard")

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = Path(__file__).with_name("dashboard_template.html")
DEFAULT_OUT = ROOT / "site"


def render_md(text: str) -> str:
    """Markdown -> HTML, then sanitized. The summaries are model output written
    from scraped web pages, so never trust them as raw HTML."""
    html = md.markdown(text or "", extensions=["sane_lists", "tables"])
    return nh3.clean(html, link_rel="noopener noreferrer nofollow")


def tldr(summary_md: str) -> str:
    """The text under '### TL;DR', up to the next heading."""
    out: list[str] = []
    grabbing = False
    for line in (summary_md or "").splitlines():
        head = line.strip().lower()
        if head.startswith("#"):
            if grabbing:
                break
            grabbing = "tl;dr" in head or "tldr" in head
            continue
        if grabbing:
            out.append(line)
    return "\n".join(out).strip()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = dtparser.parse(value)
    except (ValueError, OverflowError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _read_json_files(folder: Path) -> list[dict]:
    rows = []
    for p in folder.glob("**/*.json"):
        try:
            rows.append(json.loads(p.read_text()))
        except (json.JSONDecodeError, OSError):
            log.warning("skipping unreadable %s", p)
    return rows


def load_articles(cache_dir: Path, since: datetime) -> list[dict]:
    articles = []
    for row in _read_json_files(cache_dir):
        published = _parse_dt(row.get("published_at"))
        if not published or published < since:
            continue
        summary = row.get("summary") or ""
        articles.append({
            "author": row.get("author", ""),
            "title": row.get("title", "(untitled)"),
            "url": row.get("url", ""),
            "published_at": published.isoformat(),
            "paywalled_truncated": bool(row.get("paywalled_truncated")),
            "tone": _infer_tone(summary),
            "tickers": _extract_tickers(summary),
            "tldr_html": render_md(tldr(summary)),
            "summary_html": render_md(summary),
        })
    articles.sort(key=lambda a: a["published_at"], reverse=True)
    return articles


def load_latest_synthesis(digests_dir: Path) -> dict | None:
    digests = [d for d in _read_json_files(digests_dir) if _parse_dt(d.get("created_at"))]
    if not digests:
        return None
    latest = max(digests, key=lambda d: _parse_dt(d["created_at"]))
    return {
        "created_at": _parse_dt(latest["created_at"]).isoformat(),
        "html": render_md(latest.get("synthesis", "")),
        "article_count": len(latest.get("article_urls") or []),
    }


def build_data(days: int, cache_dir: Path, digests_dir: Path,
               now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    articles = load_articles(cache_dir, now - timedelta(days=days))
    week_ago = (now - timedelta(days=7)).isoformat()
    week = [a for a in articles if a["published_at"] >= week_ago]
    ticker_counts = Counter(t for a in week for t in a["tickers"])
    return {
        "generated_at": now.isoformat(),
        "window_days": days,
        "latest_synthesis": load_latest_synthesis(digests_dir),
        "stats": {
            "articles_7d": len(week),
            "authors_7d": len({a["author"] for a in week}),
            "top_tickers_7d": [[t, n] for t, n in ticker_counts.most_common(5)],
        },
        "authors": sorted({a["author"] for a in articles}),
        "articles": articles,
    }


def build_site(out_dir: Path, days: int = 30, cache_dir: Path | None = None,
               digests_dir: Path | None = None, now: datetime | None = None) -> dict:
    data = build_data(days, cache_dir or state.CACHE_DIR,
                      digests_dir or state.DIGESTS_DIR, now)
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEMPLATE, out_dir / "index.html")
    (out_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False))
    return data


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=30, help="How many days of articles to show.")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv if argv is not None else sys.argv[1:])
    data = build_site(args.out, args.days)
    log.info("dashboard built in %s: %d articles, synthesis=%s",
             args.out, len(data["articles"]), bool(data["latest_synthesis"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
