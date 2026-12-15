"""Read the analyst's Excel inputs into tidy pandas DataFrames.

The config's `columns` section maps dashboard field names to the headers used in
the user's own workbook, so an existing sheet can be read as-is.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

REQUIRED = {
    "coverage": ["ticker"],
    "positions": ["strategy", "ticker", "quantity"],
    "strategies": ["strategy", "benchmark"],
}
NUMERIC = {
    "coverage": ["eps_fy1", "eps_fy2", "target_multiple", "bear_eps", "bear_multiple", "bear_price"],
    "positions": ["quantity"],
    "strategies": [],
}
DEFAULT_SHEETS = {"coverage": "Coverage", "positions": "Positions", "strategies": "Strategies"}


class WorkbookError(ValueError):
    pass


@dataclass
class Inputs:
    coverage: pd.DataFrame
    positions: pd.DataFrame
    strategies: pd.DataFrame


def _tidy(raw: pd.DataFrame, kind: str, mapping: dict[str, str]) -> pd.DataFrame:
    # Match headers case- and whitespace-insensitively.
    norm = {str(c).strip().lower(): c for c in raw.columns}
    out = pd.DataFrame(index=raw.index)
    for field, header in mapping.items():
        col = norm.get(str(header).strip().lower())
        if col is not None:
            out[field] = raw[col]
    missing = [f for f in REQUIRED[kind] if f not in out.columns]
    if missing:
        want = ", ".join(f"'{mapping.get(f, f)}'" for f in missing)
        raise WorkbookError(f"{kind} sheet is missing column(s) {want}. "
                            f"Found: {', '.join(map(str, raw.columns))}")
    for f in NUMERIC[kind]:
        if f in out.columns:
            out[f] = pd.to_numeric(out[f], errors="coerce")
    for f in out.columns:
        if f not in NUMERIC[kind]:
            out[f] = out[f].map(lambda v: str(v).strip() if pd.notna(v) else "")
    out = out[out["ticker" if "ticker" in out else "strategy"].astype(bool)]
    return out.reset_index(drop=True)


def default_mapping(kind: str) -> dict[str, str]:
    """Identity mapping using the template's own headers."""
    from pm_dashboard.make_template import HEADERS
    return dict(HEADERS[kind])


def read_inputs(path: str | Path, sheets: dict | None = None,
                columns: dict | None = None) -> Inputs:
    path = Path(path)
    if not path.exists():
        raise WorkbookError(f"workbook not found: {path}")
    sheets = {**DEFAULT_SHEETS, **(sheets or {})}
    columns = columns or {}
    frames = {}
    with pd.ExcelFile(path) as xl:
        for kind, sheet in sheets.items():
            if sheet not in xl.sheet_names:
                raise WorkbookError(f"sheet '{sheet}' not found in {path.name}; has {xl.sheet_names}")
            raw = pd.read_excel(xl, sheet_name=sheet)
            frames[kind] = _tidy(raw, kind, columns.get(kind) or default_mapping(kind))

    pos = frames["positions"]
    if "role" not in pos:
        pos["role"] = "Core"
    pos["role"] = pos["role"].map(lambda r: "Hedge" if r.lower().startswith("h") else "Core")
    pos = pos[pos["quantity"].fillna(0) != 0].reset_index(drop=True)

    cov = frames["coverage"]
    if "target_basis" not in cov:
        cov["target_basis"] = "FY2"
    cov["target_basis"] = cov["target_basis"].map(lambda b: "FY1" if b.upper() == "FY1" else "FY2")

    unknown = sorted(set(pos["strategy"]) - set(frames["strategies"]["strategy"]))
    if unknown:
        raise WorkbookError(f"positions use strategies with no benchmark on the Strategies sheet: {unknown}")
    return Inputs(coverage=cov, positions=pos, strategies=frames["strategies"])
