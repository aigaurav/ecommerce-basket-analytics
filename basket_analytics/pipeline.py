"""Run the SQL layer end-to-end against a DuckDB warehouse.

The Python side only does I/O: load raw rows, write the parameter table,
execute sql/*.sql in order, enforce data-quality checks and export results.
All analytics logic lives in the SQL files.
"""

from __future__ import annotations

import time
from pathlib import Path

import duckdb
import pandas as pd

from .config import DEFAULT_DB, RAW_PARQUET, SQL_DIR, TABLES_DIR, AnalysisParams

# Tables exported to reports/tables/*.csv (name -> ORDER BY / LIMIT clause)
EXPORTS: dict[str, str] = {
    "kpi_monthly": "ORDER BY month",
    "kpi_country": "ORDER BY revenue_rank",
    "kpi_product_pareto": "ORDER BY revenue_rank LIMIT 500",
    "rfm_segment_summary": "ORDER BY segment_order",
    "rfm_grid": "ORDER BY r_score, f_score",
    "rfm_scores": "ORDER BY monetary DESC",
    "mba_pairs": "ORDER BY lift DESC",
    "mba_rules": "ORDER BY lift DESC, confidence DESC",
    "rule_sequential_conversion": "ORDER BY cross_visit_conversion_rate DESC",
    "segment_basket_profile": "ORDER BY avg_basket_value DESC",
    "segment_family_affinity": "ORDER BY segment, affinity_rank",
    "segment_top_products": "ORDER BY segment, rank_in_segment",
    "cross_sell_campaign_summary": "ORDER BY segment_order",
    "cross_sell_recommendations": "ORDER BY customer_id, rec_rank",
    "cohort_retention": "ORDER BY cohort_month, months_since_acquisition",
    "dq_row_status": "ORDER BY n_rows DESC",
    "dq_checks": "",
}


class DataQualityError(RuntimeError):
    pass


def sql_files(sql_dir: Path = SQL_DIR) -> list[Path]:
    return sorted(p for p in sql_dir.glob("[0-9][0-9]_*.sql"))


def connect(db_path: Path | str = DEFAULT_DB, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(db_path), read_only=read_only)
    if not read_only:
        # Stay friendly to an 8 GB laptop; DuckDB spills to disk beyond this.
        con.execute("SET memory_limit = '3GB'")
        con.execute("SET preserve_insertion_order = false")
    return con


def load_raw(con: duckdb.DuckDBPyConnection, source: Path | pd.DataFrame = RAW_PARQUET) -> int:
    if isinstance(source, pd.DataFrame):
        con.register("raw_df", source)
        con.execute("CREATE OR REPLACE TABLE raw_transactions AS SELECT * FROM raw_df")
        con.unregister("raw_df")
    else:
        if not Path(source).exists():
            raise FileNotFoundError(f"{source} not found - run `python main.py download` first")
        con.execute("CREATE OR REPLACE TABLE raw_transactions AS SELECT * FROM read_parquet(?)", [str(source)])
    return con.execute("SELECT COUNT(*) FROM raw_transactions").fetchone()[0]


def write_params(con: duckdb.DuckDBPyConnection, params: AnalysisParams) -> None:
    row = params.as_row()
    cols = ", ".join(f"? AS {k}" for k in row)
    con.execute(f"CREATE OR REPLACE TABLE analysis_params AS SELECT {cols}", list(row.values()))


def run_sql(con: duckdb.DuckDBPyConnection, verbose: bool = True) -> dict[str, float]:
    timings = {}
    for path in sql_files():
        t0 = time.perf_counter()
        con.execute(path.read_text())
        timings[path.name] = time.perf_counter() - t0
        if verbose:
            print(f"  [sql] {path.name:<34} {timings[path.name]:6.2f}s")
    return timings


def check_quality(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    dq = con.execute("SELECT * FROM dq_checks").df()
    failed = dq[~dq["passed"]]
    if len(failed):
        raise DataQualityError("data-quality checks failed:\n" + failed.to_string(index=False))
    return dq


def export_tables(con: duckdb.DuckDBPyConnection, out_dir: Path = TABLES_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for table, clause in EXPORTS.items():
        path = out_dir / f"{table}.csv"
        con.execute(f"COPY (SELECT * FROM {table} {clause}) TO '{path}' (HEADER, DELIMITER ',')")
        written.append(path)
    return written


def build(
    db_path: Path | str = DEFAULT_DB,
    source: Path | pd.DataFrame = RAW_PARQUET,
    params: AnalysisParams | None = None,
    export: bool = True,
    verbose: bool = True,
) -> duckdb.DuckDBPyConnection:
    """Full rebuild of the warehouse. Returns an open connection."""
    params = params or AnalysisParams()
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = connect(db_path)
    t0 = time.perf_counter()
    n = load_raw(con, source)
    if verbose:
        print(f"  [load] raw_transactions: {n:,} rows")
    write_params(con, params)
    run_sql(con, verbose=verbose)
    dq = check_quality(con)
    if verbose:
        print(f"  [dq]   {len(dq)} checks passed")
    if export:
        files = export_tables(con)
        if verbose:
            print(f"  [out]  {len(files)} tables -> {files[0].parent}")
    if verbose:
        print(f"  done in {time.perf_counter() - t0:.1f}s")
    return con
