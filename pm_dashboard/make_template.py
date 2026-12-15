"""Write the input workbook template (or a filled sample).

    python -m pm_dashboard.make_template                     # blank template + 2 example rows
    python -m pm_dashboard.make_template --sample out.xlsx   # the made-up sample book
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from pm_dashboard import sample

# dashboard field -> header in the template (matches config.example.yaml)
HEADERS = {
    "coverage": {
        "ticker": "Ticker", "name": "Name", "analyst": "Analyst", "sector": "Sector",
        "eps_fy1": "Internal EPS FY1", "eps_fy2": "Internal EPS FY2",
        "target_multiple": "Target Multiple", "target_basis": "Target Basis",
        "bear_eps": "Bear EPS", "bear_multiple": "Bear Multiple", "bear_price": "Bear Price",
    },
    "positions": {"strategy": "Strategy", "ticker": "Ticker", "quantity": "Quantity", "role": "Role"},
    "strategies": {"strategy": "Strategy", "benchmark": "Benchmark"},
}
SHEET_NAMES = {"coverage": "Coverage", "positions": "Positions", "strategies": "Strategies"}
NOTES = {
    "coverage": "Ticker = Bloomberg ticker incl. yellow key (e.g. NVDA US Equity). EPS in the stock's "
                "trading currency. Target Basis = FY1 or FY2. Bear Price overrides Bear EPS x Bear Multiple.",
    "positions": "Quantity is signed: + long, - short. Role = Core or Hedge.",
    "strategies": "One benchmark per strategy (Bloomberg ticker, e.g. SOX Index).",
}

EXAMPLES = {
    "coverage": [sample.COVERAGE[0], sample.COVERAGE[-1]],
    "positions": [sample.POSITIONS[0], sample.POSITIONS[5]],
    "strategies": [sample.STRATEGIES[0]],
}
FULL = {"coverage": sample.COVERAGE, "positions": sample.POSITIONS, "strategies": sample.STRATEGIES}


def write(path: Path, rows_by_kind: dict) -> Path:
    wb = Workbook()
    wb.remove(wb.active)
    head_font, head_fill = Font(bold=True), PatternFill("solid", fgColor="E8EEF8")
    for kind, sheet in SHEET_NAMES.items():
        ws = wb.create_sheet(sheet)
        headers = list(HEADERS[kind].values())
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill = head_font, head_fill
        for row in rows_by_kind[kind]:
            ws.append(list(row))
        for i, h in enumerate(headers, start=1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = max(12, len(h) + 4)
        ws.freeze_panes = "A2"
        ws.cell(1, len(headers) + 2, NOTES[kind]).font = Font(italic=True, color="666666")
        if kind == "positions":
            dv = DataValidation(type="list", formula1='"Core,Hedge"', allow_blank=True)
            ws.add_data_validation(dv)
            dv.add("D2:D2000")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("out", nargs="?", default=str(Path(__file__).with_name("coverage_template.xlsx")))
    p.add_argument("--sample", action="store_true", help="write the full made-up sample book")
    a = p.parse_args(argv if argv is not None else sys.argv[1:])
    out = write(Path(a.out), FULL if a.sample else EXAMPLES)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
