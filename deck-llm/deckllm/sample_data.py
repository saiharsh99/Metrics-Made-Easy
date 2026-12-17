"""A small invented retail warehouse for trying the pipeline end to end.
Every number in it is synthetic; it is not market or company data."""

from __future__ import annotations

import random
import sqlite3
from pathlib import Path

REGIONS = {"North": 1.0, "South": 0.8, "East": 1.1, "West": 0.9}
CHANNELS = {"Online": 0.55, "Retail": 0.35, "Partner": 0.10}
CATEGORIES = {"Electronics": (220, 0.22), "Home": (90, 0.38), "Apparel": (55, 0.52), "Beauty": (35, 0.61)}
MONTHS = [f"{y}-{m:02d}" for y in (2025, 2026) for m in range(1, 13)][:18]  # 2025-01 .. 2026-06


def build(path: Path, seed: int = 7) -> Path:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY, order_date TEXT, region TEXT, channel TEXT,
            product_category TEXT, units INTEGER, revenue REAL, cost REAL);
        CREATE TABLE targets (month TEXT, region TEXT, revenue_target REAL);
    """)
    oid = 0
    for mi, month in enumerate(MONTHS):
        season = 1.35 if month.endswith(("-11", "-12")) else 1.0
        for region, rw in REGIONS.items():
            growth = 1 + mi * (0.025 if region == "West" else 0.01)
            actual = 0.0
            for _ in range(int(60 * rw * season * growth)):
                oid += 1
                channel = rng.choices(list(CHANNELS), weights=list(CHANNELS.values()))[0]
                cat = rng.choice(list(CATEGORIES))
                price, margin = CATEGORIES[cat]
                units = rng.randint(1, 4)
                revenue = round(units * price * rng.uniform(0.8, 1.2), 2)
                cost = round(revenue * (1 - margin * rng.uniform(0.85, 1.1)), 2)
                day = rng.randint(1, 28)
                con.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)",
                            (oid, f"{month}-{day:02d}", region, channel, cat, units, revenue, cost))
                actual += revenue
            target = round(actual * rng.uniform(0.9, 1.1), -2)
            con.execute("INSERT INTO targets VALUES (?,?,?)", (month, region, target))
    con.commit()
    con.close()
    return path
