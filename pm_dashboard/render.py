"""Write the dashboard as one self-contained HTML file (data inlined), atomically."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

TEMPLATE = Path(__file__).with_name("dashboard_template.html")
MARKER = "/*__DATA__*/null"


def clean(v):
    """NaN/inf -> None, recursively (JSON has no NaN)."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    return v


def to_html(data: dict) -> str:
    payload = json.dumps(clean(data), default=str, ensure_ascii=False, allow_nan=False)
    # Make the JSON safe inside a <script> element.
    payload = payload.replace("</", "<\\/").replace("<!--", "<\\!--")
    tpl = TEMPLATE.read_text(encoding="utf-8")
    if MARKER not in tpl:
        raise RuntimeError("template is missing the data marker")
    return tpl.replace(MARKER, payload, 1)


def write(path: Path, data: dict) -> Path:
    """Write to a temp file and swap it in, so the PM never opens a half-written page."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(to_html(data), encoding="utf-8")
    os.replace(tmp, path)
    return path
