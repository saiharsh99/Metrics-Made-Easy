"""ofinder CLI.

    ofinder ingest-keywords ceramic-flower-pots samples/sample_keywords_*.csv
    ofinder ingest-products ceramic-flower-pots samples/sample_amazon_*.csv
    ofinder tag             ceramic-flower-pots --taxonomy taxonomies/ceramic-flower-pots.json
    ofinder gaps            ceramic-flower-pots --taxonomy taxonomies/ceramic-flower-pots.json
    ofinder brief           ceramic-flower-pots --taxonomy taxonomies/... -o brief.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, db, report
from .analysis.gap import compute_gaps, tag_category
from .ingest import amazon_csv, keyword_csv, save_keywords, save_products
from .taxonomy import load as load_taxonomy

DEFAULT_WORKSPACE = "workspace.db"


def _taxonomy_path(args) -> Path:
    if args.taxonomy:
        return Path(args.taxonomy)
    guess = Path("taxonomies") / f"{args.category}.json"
    if guess.exists():
        return guess
    raise SystemExit(
        f"no taxonomy given and {guess} does not exist. Pass --taxonomy <file>."
    )


def cmd_ingest_keywords(args) -> int:
    conn = db.connect(args.workspace)
    records = keyword_csv.read(args.csv)
    if not records:
        print(f"{args.csv}: no keyword rows found", file=sys.stderr)
        return 1
    cat_id = db.upsert_category(conn, args.category, args.name, "IN", "INR")
    save_keywords(conn, cat_id, records)
    months = sorted({m for r in records for m in r.volumes})
    print(f"{len(records)} keywords ingested into {args.workspace}")
    if months:
        print(f"months covered: {months[0]} to {months[-1]} ({len(months)} months)")
        if len(months) < 24:
            print(
                f"note: {len(months)} months of history. 24 gives a clean "
                "year-on-year comparison; fewer lowers confidence on every score."
            )
    return 0


def cmd_ingest_products(args) -> int:
    conn = db.connect(args.workspace)
    records = amazon_csv.read(args.csv)
    if not records:
        print(f"{args.csv}: no product rows found", file=sys.stderr)
        return 1
    cat_id = db.upsert_category(conn, args.category, args.name, "IN", "INR")
    save_products(conn, cat_id, records)
    sized = sum(1 for r in records if r.size_value is not None)
    print(f"{len(records)} SKUs ingested into {args.workspace}")
    print(f"size parsed for {sized}/{len(records)} SKUs")
    if sized < len(records):
        print(
            f"note: {len(records) - sized} SKUs have no parseable size and will not "
            "count as supply for any size attribute."
        )
    return 0


def cmd_tag(args) -> int:
    conn = db.connect(args.workspace)
    cat_id = db.get_category_id(conn, args.category)
    taxonomy = load_taxonomy(_taxonomy_path(args))
    stats = tag_category(conn, cat_id, taxonomy, use_llm=args.llm)
    print(f"keywords tagged: {stats['keywords_tagged']}")
    print(f"products tagged: {stats['products_tagged']}")
    unmapped = stats["keywords_unmapped"]
    print(f"keywords the taxonomy could not place: {len(unmapped)}")
    if unmapped and args.show_unmapped:
        for phrase in unmapped:
            print(f"  - {phrase}")
        print("\nAdd terms for these to the taxonomy, or re-run with --llm to map them.")
    for s in stats["suggestions"]:
        print(f"  suggested attribute: {s.get('label')} ({s.get('kind')})")
    return 0


def cmd_gaps(args) -> int:
    conn = db.connect(args.workspace)
    cat_id = db.get_category_id(conn, args.category)
    taxonomy = load_taxonomy(_taxonomy_path(args))
    gaps = compute_gaps(conn, cat_id, taxonomy)
    if not gaps:
        print(
            "no gaps computed. Ingest keywords and products, then run `ofinder tag`.",
            file=sys.stderr,
        )
        return 1
    if args.json:
        print(report.render_json(gaps))
    else:
        print(report.summary_table(report.shortlist(gaps, limit=args.limit)))
    return 0


def cmd_brief(args) -> int:
    conn = db.connect(args.workspace)
    cat_id = db.get_category_id(conn, args.category)
    taxonomy = load_taxonomy(_taxonomy_path(args))
    gaps = compute_gaps(conn, cat_id, taxonomy)
    if not gaps:
        print("no gaps computed; run `ofinder tag` first.", file=sys.stderr)
        return 1
    text = report.render(
        gaps, taxonomy.category_name, args.workspace, shortlist_size=args.limit
    )
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"brief written to {args.out} ({len(gaps)} attributes, top {args.limit})")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ofinder",
        description="Find demand-supply gaps from Google search demand and "
        "Amazon.in supply (Phase 1, India).",
    )
    p.add_argument("--version", action="version", version=f"ofinder {__version__}")
    p.add_argument(
        "--workspace", default=DEFAULT_WORKSPACE, help=f"SQLite file (default {DEFAULT_WORKSPACE})"
    )
    sub = p.add_subparsers(dest="command", required=True)

    def add(name: str, fn, help_: str):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("category", help="category slug, e.g. ceramic-flower-pots")
        sp.set_defaults(func=fn)
        return sp

    ik = add("ingest-keywords", cmd_ingest_keywords, "load a Keyword Planner CSV export")
    ik.add_argument("csv")
    ik.add_argument("--name", help="display name for a new category")

    ip = add("ingest-products", cmd_ingest_products, "load an Amazon.in catalogue CSV")
    ip.add_argument("csv")
    ip.add_argument("--name", help="display name for a new category")

    tg = add("tag", cmd_tag, "tag keywords and products against the taxonomy")
    tg.add_argument("--taxonomy")
    tg.add_argument("--llm", action="store_true", help="map leftovers with Claude (needs ANTHROPIC_API_KEY)")
    tg.add_argument("--show-unmapped", action="store_true")

    gp = add("gaps", cmd_gaps, "print the ranked demand-supply gaps")
    gp.add_argument("--taxonomy")
    gp.add_argument("--limit", type=int, default=15)
    gp.add_argument("--json", action="store_true")

    br = add("brief", cmd_brief, "write the full opportunity brief")
    br.add_argument("--taxonomy")
    br.add_argument("--limit", type=int, default=10)
    br.add_argument("-o", "--out")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
