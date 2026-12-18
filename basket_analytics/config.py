"""Project paths and analysis parameters (single source of truth)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
SQL_DIR = ROOT / "sql"
REPORTS_DIR = ROOT / "reports"
TABLES_DIR = REPORTS_DIR / "tables"
FIGURES_DIR = REPORTS_DIR / "figures"

DATASET_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
RAW_ZIP = RAW_DIR / "online_retail_ii.zip"
RAW_XLSX_NAME = "online_retail_II.xlsx"
RAW_XLSX_SHA256 = "bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980"
RAW_PARQUET = RAW_DIR / "online_retail_ii.parquet"

DEFAULT_DB = DATA_DIR / "warehouse.duckdb"


@dataclass(frozen=True)
class AnalysisParams:
    """Knobs that the SQL layer reads from the `analysis_params` table.

    Kept in SQL (not string-templated) so every query is plain, runnable SQL.
    """

    # Market basket analysis
    min_item_support: float = 0.01     # apriori pruning: item must be in >=1% of baskets
    min_pair_support: float = 0.005    # pair must be in >=0.5% of baskets
    min_pair_baskets: int = 30         # ...and in at least this many baskets (small-data guard)
    min_lift: float = 1.0              # only positively associated pairs
    max_basket_items: int = 250        # drop bulk/wholesale outlier invoices from pair mining
    # Sequential (cross-visit) conversion
    conversion_window_days: int = 90
    top_rules_for_conversion: int = 200
    # Cross-sell targeting
    recs_per_customer: int = 3
    min_rule_confidence: float = 0.25

    def as_row(self) -> dict:
        return asdict(self)
