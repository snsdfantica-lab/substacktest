"""Made-up sample book used by the fake Bloomberg, the tests and the preview.

None of these numbers are real estimates or positions.
"""

# ticker, name, analyst, sector, eps_fy1, eps_fy2, target_multiple, basis, bear_eps, bear_multiple, bear_price
COVERAGE = [
    ("NVDA US Equity", "NVIDIA", "Analyst A", "Compute", 4.60, 6.10, 32, "FY2", 4.20, 22, None),
    ("AMD US Equity", "AMD", "Analyst A", "Compute", 4.10, 6.00, 30, "FY2", 3.60, 20, None),
    ("AVGO US Equity", "Broadcom", "Analyst A", "Compute", 6.80, 8.70, 30, "FY2", 6.00, 22, None),
    ("MRVL US Equity", "Marvell", "Analyst A", "Compute", 2.80, 3.70, 28, "FY2", 2.20, 18, None),
    ("ALAB US Equity", "Astera Labs", "Analyst A", "Connectivity", 1.90, 2.80, 55, "FY2", 1.40, 30, None),
    ("CRDO US Equity", "Credo", "Analyst A", "Connectivity", 1.70, 2.40, 45, "FY2", 1.20, 28, None),
    ("MU US Equity", "Micron", "Analyst B", "Memory", 9.50, 13.00, 11, "FY2", 6.00, 8, None),
    ("000660 KS Equity", "SK hynix", "Analyst B", "Memory", 30000, 42000, 9, "FY2", 20000, 6, None),
    ("TSM US Equity", "TSMC ADR", "Analyst C", "Foundry", 11.50, 14.00, 22, "FY2", 10.00, 15, None),
    ("2330 TT Equity", "TSMC", "Analyst C", "Foundry", 70.0, 85.0, 22, "FY2", 60.0, 15, None),
    ("INTC US Equity", "Intel", "Analyst C", "Foundry", 0.60, 1.10, 24, "FY2", 0.20, 18, None),
    ("ASML US Equity", "ASML ADR", "Analyst D", "Semicap", 28.0, 33.0, 32, "FY2", 22.0, 24, None),
    ("AMAT US Equity", "Applied Materials", "Analyst D", "Semicap", 9.80, 11.00, 22, "FY2", 8.00, 15, None),
    ("LRCX US Equity", "Lam Research", "Analyst D", "Semicap", 4.20, 4.90, 24, "FY2", 3.30, 16, None),
    ("KLAC US Equity", "KLA", "Analyst D", "Semicap", 33.0, 37.0, 25, "FY2", None, None, 600),
]

# strategy, ticker, quantity (signed), role
POSITIONS = [
    ("AI Compute", "NVDA US Equity", 60000, "Core"),
    ("AI Compute", "AVGO US Equity", 25000, "Core"),
    ("AI Compute", "ALAB US Equity", 30000, "Core"),
    ("AI Compute", "CRDO US Equity", 40000, "Core"),
    ("AI Compute", "INTC US Equity", -150000, "Core"),
    ("AI Compute", "SMH US Equity", -22000, "Hedge"),
    ("Memory", "MU US Equity", 50000, "Core"),
    ("Memory", "000660 KS Equity", 12000, "Core"),
    ("Memory", "SOXX US Equity", -18000, "Hedge"),
    ("Asia Foundry", "2330 TT Equity", 250000, "Core"),
    ("Asia Foundry", "EWT US Equity", -60000, "Hedge"),
    ("Semicap", "ASML US Equity", 4000, "Core"),
    ("Semicap", "AMAT US Equity", 15000, "Core"),
    ("Semicap", "LRCX US Equity", 30000, "Core"),
    ("Semicap", "KLAC US Equity", 2500, "Core"),
    ("Semicap", "QQQ US Equity", -9000, "Hedge"),
]

STRATEGIES = [
    ("AI Compute", "SOX Index"),
    ("Memory", "SOX Index"),
    ("Asia Foundry", "TWSE Index"),
    ("Semicap", "NDX Index"),
]

# Fake market parameters: (start price, currency, beta to semis factor, daily idio vol)
MARKET = {
    "NVDA US Equity": (140, "USD", 1.5, 0.020), "AMD US Equity": (125, "USD", 1.4, 0.022),
    "AVGO US Equity": (230, "USD", 1.2, 0.017), "MRVL US Equity": (90, "USD", 1.5, 0.024),
    "ALAB US Equity": (120, "USD", 1.8, 0.035), "CRDO US Equity": (70, "USD", 1.8, 0.035),
    "MU US Equity": (105, "USD", 1.4, 0.022), "000660 KS Equity": (190000, "KRW", 1.3, 0.020),
    "TSM US Equity": (200, "USD", 1.1, 0.013), "2330 TT Equity": (1050, "TWD", 1.0, 0.011),
    "INTC US Equity": (22, "USD", 0.9, 0.025), "ASML US Equity": (720, "USD", 1.1, 0.016),
    "AMAT US Equity": (175, "USD", 1.2, 0.017), "LRCX US Equity": (75, "USD", 1.3, 0.018),
    "KLAC US Equity": (700, "USD", 1.2, 0.015),
    "SMH US Equity": (250, "USD", 1.0, 0.004), "SOXX US Equity": (225, "USD", 1.0, 0.004),
    "EWT US Equity": (55, "USD", 0.7, 0.007), "QQQ US Equity": (510, "USD", 0.6, 0.006),
    "SOX Index": (5100, "USD", 1.0, 0.000), "TWSE Index": (22500, "TWD", 0.7, 0.005),
    "NDX Index": (21000, "USD", 0.6, 0.005),
    "TWDUSD Curncy": (1 / 32.5, "USD", 0.0, 0.003), "KRWUSD Curncy": (1 / 1400, "USD", 0.0, 0.004),
}
