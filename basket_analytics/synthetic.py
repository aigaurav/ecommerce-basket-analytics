"""Synthetic transactions in the exact raw schema of Online Retail II.

Used by the test-suite and CI (no 45 MB download needed) and handy for demos.
It deliberately plants known structure so tests can assert the SQL finds it:
  * a complementary pair (BUCKET -> SPADE) bought together ~70% of the time
  * colour variants of one product (PINK/BLUE POLKADOT CUP)
  * cancellations, postage lines, zero prices, guest checkouts, exact duplicates
  * customers with very different recency / frequency / spend
"""

from __future__ import annotations

import numpy as np
import pandas as pd

CATALOGUE = [
    ("10001", "GIRLS VINTAGE TIN SEASIDE BUCKET", 2.55),
    ("10002", "RED METAL BEACH SPADE", 1.25),
    ("10003", "PINK POLKADOT CUP", 0.85),
    ("10004", "BLUE POLKADOT CUP", 0.85),
    ("10005", "WHITE HANGING HEART T-LIGHT HOLDER", 2.95),
    ("10006", "JUMBO BAG RED RETROSPOT", 2.08),
    ("10007", "REGENCY CAKESTAND 3 TIER", 12.75),
    ("10008", "ASSORTED COLOUR BIRD ORNAMENT", 1.69),
    ("10009", "PARTY BUNTING", 4.95),
    ("10010", "LUNCH BAG BLACK SKULL", 1.65),
    ("10011", "SET OF 3 CAKE TINS PANTRY DESIGN", 4.95),
    ("10012", "PACK OF 72 RETROSPOT CAKE CASES", 0.55),
    ("10013", "NATURAL SLATE HEART CHALKBOARD", 2.95),
    ("10014", "HOME BUILDING BLOCK WORD", 5.95),
    ("10015", "PAPER CHAIN KIT 50S CHRISTMAS", 2.95),
    ("10016", "HOT WATER BOTTLE KEEP CALM", 4.65),
    ("10017", "CHOCOLATE HOT WATER BOTTLE", 4.95),
    ("10018", "WOODEN FRAME ANTIQUE WHITE", 2.95),
    ("10019", "SMALL POPCORN HOLDER", 0.85),
    ("10020", "SPOTTY BUNTING", 4.95),
]


def generate(n_customers: int = 600, n_invoices: int = 4000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2010-01-04")
    days = 700
    # Customer "activity" drives frequency/spend heterogeneity; ~15% guest checkouts.
    activity = rng.pareto(1.3, n_customers) + 0.2
    activity /= activity.sum()
    # Each customer is active in a window, giving a spread of recency.
    last_day = rng.integers(30, days, n_customers)
    codes = [c for c, _, _ in CATALOGUE]
    prices = {c: p for c, _, p in CATALOGUE}
    descs = {c: d for c, d, _ in CATALOGUE}
    planted = {"10001", "10002", "10003", "10004"}   # only appear via the planted patterns below
    background = [c for c in codes if c not in planted]
    popularity = np.linspace(2.0, 0.4, len(background))
    popularity /= popularity.sum()

    rows = []
    for i in range(n_invoices):
        is_guest = rng.random() < 0.15
        cust = None if is_guest else int(rng.choice(n_customers, p=activity))
        hi = int(last_day[cust]) if cust is not None else days
        day = int(rng.integers(0, max(hi, 1)))
        ts = start + pd.Timedelta(days=day, hours=int(rng.integers(8, 18)), minutes=int(rng.integers(0, 60)))
        k = int(rng.integers(1, 7))
        items = set(rng.choice(background, size=k, replace=False, p=popularity))
        if rng.random() < 0.10:                       # planted complement
            items |= {"10001", "10002"} if rng.random() < 0.7 else {"10001"}
        if rng.random() < 0.08:                       # planted colour variants
            items |= {"10003", "10004"}
        inv = str(500000 + i)
        country = "United Kingdom" if rng.random() < 0.85 else str(rng.choice(["France", "Germany", "EIRE", "Spain"]))
        cid = None if cust is None else str(12000 + cust)
        for code in sorted(items):
            rows.append((inv, code, descs[code], int(rng.integers(1, 25)), ts, prices[code], cid, country))
        if rng.random() < 0.05:
            rows.append((inv, "POST", "POSTAGE", 1, ts, 18.0, cid, country))
        if cid is not None and rng.random() < 0.03:   # a partial cancellation
            code = sorted(items)[0]
            rows.append(("C" + inv, code, descs[code], -1, ts + pd.Timedelta(days=2), prices[code], cid, country))
    # data defects the cleaner must handle
    rows.append(("599998", "10005", descs["10005"], 5, start, 0.0, "12001", "United Kingdom"))
    rows.append(("599999", "10006", descs["10006"], -3, start, 2.08, None, "United Kingdom"))
    rows.append(("A599999", "B", "Adjust bad debt", 1, start, 500.0, None, "United Kingdom"))
    df = pd.DataFrame(rows, columns=["invoice", "stock_code", "description", "quantity",
                                     "invoice_date", "price", "customer_id", "country"])
    df = pd.concat([df, df.head(25)], ignore_index=True)  # exact duplicates
    df["source_sheet"] = "synthetic"
    return df
