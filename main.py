"""E-Commerce Basket Analytics - command line entry point.

    python main.py download            # fetch + convert UCI Online Retail II
    python main.py build               # run the SQL warehouse + analytics, export tables
    python main.py report              # charts + reports/INSIGHTS.md
    python main.py all                 # download -> build -> report
    python main.py build --synthetic   # same pipeline on generated data (no download)
    python main.py query "SELECT * FROM rfm_segment_summary"
"""

from __future__ import annotations

import argparse
import sys

from basket_analytics import charts, insights, pipeline
from basket_analytics.config import DATA_DIR, DEFAULT_DB, AnalysisParams

SYNTHETIC_DB = DATA_DIR / "synthetic.duckdb"


def cmd_download(args) -> None:
    from basket_analytics.download import download
    download(force=args.force)


def cmd_build(args) -> None:
    source = pipeline.RAW_PARQUET
    if args.synthetic:
        from basket_analytics.synthetic import generate
        source = generate()
        if args.db == str(DEFAULT_DB):     # never overwrite the real warehouse / reports with demo data
            args.db = str(SYNTHETIC_DB)
    params = AnalysisParams(min_item_support=args.min_item_support, min_pair_support=args.min_pair_support)
    print(f"Building warehouse -> {args.db}")
    pipeline.build(db_path=args.db, source=source, params=params, export=not args.synthetic).close()


def cmd_report(args) -> None:
    con = pipeline.connect(args.db, read_only=True)
    figs = charts.render_all(con)
    print(f"  [fig]  {len(figs)} charts -> {figs[0].parent}")
    path = insights.build_report(con)
    print(f"  [md]   {path}")
    con.close()


def cmd_all(args) -> None:
    if not args.synthetic:
        cmd_download(args)
    cmd_build(args)
    if args.synthetic:
        print(f"  synthetic run: reports/ left untouched; explore with  python main.py --db {args.db} query \"...\"")
        return
    cmd_report(args)


def cmd_query(args) -> None:
    con = pipeline.connect(args.db, read_only=True)
    print(con.sql(args.sql))


def main(argv: list[str] | None = None) -> None:
    defaults = AnalysisParams()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=str(DEFAULT_DB), help="DuckDB warehouse path")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("download")
    d.add_argument("--force", action="store_true")
    d.set_defaults(func=cmd_download)

    for name, fn in (("build", cmd_build), ("all", cmd_all)):
        b = sub.add_parser(name)
        b.add_argument("--synthetic", action="store_true", help="use generated data instead of the UCI dataset")
        b.add_argument("--min-item-support", type=float, default=defaults.min_item_support)
        b.add_argument("--min-pair-support", type=float, default=defaults.min_pair_support)
        b.add_argument("--force", action="store_true")
        b.set_defaults(func=fn)

    sub.add_parser("report").set_defaults(func=cmd_report)

    q = sub.add_parser("query")
    q.add_argument("sql")
    q.set_defaults(func=cmd_query)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except pipeline.DataQualityError as err:
        print(err, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
