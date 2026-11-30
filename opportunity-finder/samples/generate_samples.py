#!/usr/bin/env python3
"""Generate the synthetic sample dataset for ceramic flower pots.

THE NUMBERS HERE ARE INVENTED. They exist so the pipeline runs end to end
before you have real data, and so the tests have something stable to assert on.
They are shaped to look like Indian ceramic-planter demand (monsoon and festive
peaks, small sizes dominating supply) but they are not market data. Replace with
a real Keyword Planner export and a real catalogue read before trusting any
output.

Deterministic: same seed, same files.

    python3 samples/generate_samples.py
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

SEED = 20261130
MONTHS = [
    f"{y}-{m:02d}"
    for y, m in (
        [(2024, m) for m in range(11, 13)]
        + [(2025, m) for m in range(1, 13)]
        + [(2026, m) for m in range(1, 11)]
    )
]
# Monsoon planting (Jun-Aug) and the festive/housewarming run (Oct-Nov).
SEASON = {1: 0.9, 2: 0.95, 3: 1.0, 4: 1.0, 5: 1.05, 6: 1.3, 7: 1.35,
          8: 1.25, 9: 1.05, 10: 1.2, 11: 1.15, 12: 0.95}

# (phrase, searches/month at the start of the window, annual growth factor)
KEYWORDS = [
    ("ceramic flower pot", 9900, 1.15),
    ("ceramic pot for plants", 6600, 1.2),
    ("ceramic planter online india", 2400, 1.25),
    # Small sizes: a mature, crowded part of the market.
    ("4 inch ceramic pot", 1900, 0.95),
    ("4 inch pot for succulents", 1300, 0.9),
    ("small ceramic pot for succulents", 1600, 0.95),
    ("3 inch ceramic pot", 720, 0.95),
    ("6 inch ceramic pot", 2900, 1.05),
    ("6 inch ceramic planter with drainage hole", 880, 1.35),
    ("8 inch ceramic pot", 1300, 1.2),
    # Large sizes: where the demand is moving.
    ("10 inch ceramic pot", 590, 1.75),
    ("12 inch ceramic planter", 480, 1.95),
    ("12 inch ceramic pot for indoor plants", 320, 2.1),
    ("14 inch ceramic planter", 170, 1.9),
    ("16 inch ceramic planter", 110, 1.85),
    ("large ceramic floor planter", 720, 2.0),
    ("tall ceramic planter for living room", 390, 2.15),
    ("big ceramic pot for areca palm", 260, 2.05),
    # Features.
    ("self watering ceramic pot", 880, 2.3),
    ("self watering planter indoor", 1600, 2.15),
    ("ceramic pot with drainage hole", 1900, 1.4),
    ("ceramic pot with saucer", 1300, 1.45),
    ("ceramic planter with tray", 880, 1.4),
    ("leak proof ceramic planter", 320, 1.7),
    ("ceramic pot without drainage hole", 260, 1.05),
    ("hanging ceramic planter", 1300, 1.3),
    ("ceramic planter with wooden stand", 720, 1.5),
    ("white ceramic pot", 3600, 1.1),
    ("matte ceramic planter", 590, 1.4),
    ("pastel ceramic pots", 390, 1.25),
    ("glazed ceramic planter", 480, 1.15),
    ("terracotta look ceramic pot", 210, 1.3),
    ("handmade ceramic planter", 1000, 1.35),
    ("hand painted ceramic pot", 880, 1.15),
    ("khurja pottery planter", 390, 1.4),
    # Occasions.
    ("ceramic pot for money plant", 2400, 1.25),
    ("ceramic pot for snake plant", 1300, 1.45),
    ("ceramic pot for office desk", 720, 1.3),
    ("indoor ceramic planter", 2900, 1.3),
    ("outdoor ceramic planter for balcony", 1000, 1.5),
    ("ceramic planter gift set", 590, 1.4),
    ("housewarming plant gift", 880, 1.3),
    ("set of 3 ceramic pots", 1600, 1.2),
    # Problems, in consumers' words.
    ("unbreakable ceramic pot", 170, 1.6),
    ("ceramic pot breakage in delivery", 90, 1.5),
    ("lightweight large planter", 260, 1.65),
    ("breathable ceramic pot root rot", 70, 1.55),
]

# (asin, brand, title, bullets, price, rating, reviews)
# Supply deliberately piles into 4-6 inch, thins out above 10 inch, and barely
# touches self-watering or leak-proofing - that is the gap the tool should find.
def _pots() -> list[tuple]:
    rng = random.Random(SEED)
    rows: list[tuple] = []
    plan = [
        # (size label, how many SKUs, price range)
        ("3 inch", 6, (199, 399)),
        ("4 inch", 22, (249, 599)),
        ("5 inch", 11, (349, 749)),
        ("6 inch", 20, (399, 999)),
        ("8 inch", 9, (699, 1499)),
        ("10 inch", 4, (999, 2199)),
        ("12 inch", 2, (1599, 2999)),
        ("14 inch", 1, (2499, 3499)),
    ]
    brands = ["Pottery Den", "Chumbak Home", "The Decor Kart", "Khurja Craft",
              "Nestroots", "Ugaoo", "Bombay Greens", "Mitti Studio", "Casa Decor"]
    finishes = ["White Matte", "Glazed Blue", "Pastel Pink", "Hand Painted",
                "Off White Minimal", "Terracotta Look", "Glossy Teal"]
    n = 0
    for label, count, (lo, hi) in plan:
        for _ in range(count):
            n += 1
            brand = rng.choice(brands)
            finish = rng.choice(finishes)
            has_drainage = rng.random() < 0.72
            has_saucer = rng.random() < 0.3
            is_set = rng.random() < 0.28 and label in ("3 inch", "4 inch", "5 inch", "6 inch")
            occasion = rng.choice(
                ["for Indoor Plants", "for Succulents", "for Money Plant",
                 "for Office Desk", "for Balcony Garden", "for Home Decor"]
            )
            title = (
                f"{brand} {finish} Ceramic Pot {label} {occasion}"
                + (" (Set of 3)" if is_set else "")
                + (" with Drainage Hole" if has_drainage else "")
            )
            bullets = [
                f"Size: {label} diameter, premium ceramic build",
                "Drainage hole at the base for healthy roots" if has_drainage
                else "Closed base, no drainage hole",
                "Includes matching saucer / tray" if has_saucer
                else "Saucer sold separately",
                f"Ideal {occasion.replace('for ', '')}, indoor and table top use",
                "Wipe clean with a damp cloth",
            ]
            rows.append(
                (
                    f"B0SAMP{n:04d}", brand, title, " | ".join(bullets),
                    rng.randrange(lo, hi), label,
                    round(rng.uniform(3.6, 4.6), 1), rng.randrange(8, 900),
                )
            )
    # The handful of exceptions that exist in the real catalogue.
    rows += [
        ("B0SAMPX01", "Nestroots", "Nestroots Self Watering Ceramic Planter 6 inch for Indoor Plants",
         "Self watering water reservoir holds 7 days of water | 6 inch diameter | "
         "Drainage hole with plug | Indoor table top",
         1299, "6 inch", 4.1, 142),
        ("B0SAMPX02", "Ugaoo", "Ugaoo Large Ceramic Floor Planter 16 inch Tall Planter for Living Room",
         "16 inch floor planter | Weather resistant glazed finish | Drainage hole | "
         "Heavy ceramic build, best kept in one place",
         4499, "16 inch", 3.9, 23),
        ("B0SAMPX03", "Pottery Den", "Pottery Den Handmade Ceramic Planter 10 inch with Wooden Stand",
         "Handmade studio pottery | 10 inch | With wooden stand | Drainage hole and saucer included",
         2899, "10 inch", 4.4, 61),
        ("B0SAMPX04", "Casa Decor", "Casa Decor Hanging Ceramic Planter 5 inch with Macrame Rope",
         "Hanging planter with macrame rope | 5 inch | No drainage hole, closed base",
         749, "5 inch", 4.0, 88),
    ]
    return rows


def main() -> None:
    out = Path(__file__).parent
    rng = random.Random(SEED)

    with (out / "sample_keywords_ceramic_flower_pots.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Keyword"] + [f"Searches: {m}" for m in MONTHS])
        for phrase, base, growth in KEYWORDS:
            row = [phrase]
            for i, month in enumerate(MONTHS):
                trend = growth ** (i / 12)
                season = SEASON[int(month.split("-")[1])]
                noise = rng.uniform(0.9, 1.1)
                row.append(int(base * trend * season * noise))
            w.writerow(row)

    with (out / "sample_amazon_ceramic_flower_pots.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["asin", "brand", "title", "bullets", "price_inr", "size_label",
                    "rating", "review_count"])
        w.writerows(_pots())

    print("wrote sample_keywords_ceramic_flower_pots.csv "
          f"({len(KEYWORDS)} keywords x {len(MONTHS)} months)")
    print(f"wrote sample_amazon_ceramic_flower_pots.csv ({len(_pots())} SKUs)")


if __name__ == "__main__":
    main()
