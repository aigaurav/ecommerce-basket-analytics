"""Fetch the UCI Online Retail II dataset and convert it to a single Parquet file.

Source: Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository.
https://doi.org/10.24432/C5CG6D  (CC BY 4.0)

The workbook has two sheets (Year 2009-2010, Year 2010-2011) with ~1.07M invoice lines
from a UK-based online gift retailer. We keep the raw columns untouched; all cleaning
happens in SQL (sql/01_staging.sql) so the rules are auditable.
"""

from __future__ import annotations

import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

from .config import DATASET_URL, RAW_DIR, RAW_PARQUET, RAW_XLSX_NAME, RAW_XLSX_SHA256, RAW_ZIP

RAW_COLUMNS = {
    "Invoice": "invoice",
    "StockCode": "stock_code",
    "Description": "description",
    "Quantity": "quantity",
    "InvoiceDate": "invoice_date",
    "Price": "price",
    "Customer ID": "customer_id",
    "Country": "country",
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_zip(url: str = DATASET_URL, dest: Path = RAW_ZIP, retries: int = 3) -> Path:
    if dest.exists():
        print(f"[download] using cached {dest.relative_to(dest.parents[2])}")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            print(f"[download] {url} (attempt {attempt})")
            req = urllib.request.Request(url, headers={"User-Agent": "basket-analytics/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                dest.write_bytes(resp.read())
            return dest
        except OSError as err:  # connection resets are common on the UCI mirror
            last_err = err
    raise RuntimeError(f"download failed after {retries} attempts: {last_err}")


def read_workbook(zip_path: Path = RAW_ZIP) -> pd.DataFrame:
    with zipfile.ZipFile(zip_path) as zf:
        xlsx = zf.read(RAW_XLSX_NAME)
    digest = _sha256(xlsx)
    if digest != RAW_XLSX_SHA256:
        raise ValueError(f"checksum mismatch for {RAW_XLSX_NAME}: {digest}")
    print("[download] checksum OK, parsing both sheets (calamine engine)...")
    sheets = pd.read_excel(io.BytesIO(xlsx), sheet_name=None, engine="calamine", dtype=str)
    frames = []
    for name, df in sheets.items():
        df = df.rename(columns=RAW_COLUMNS)[list(RAW_COLUMNS.values())]
        df["source_sheet"] = name
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    # Light typing only; semantic cleaning is done in SQL.
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce").astype("Int64")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["invoice_date"] = pd.to_datetime(df["invoice_date"], errors="coerce")
    df["customer_id"] = df["customer_id"].str.replace(r"\.0$", "", regex=True)
    for col in ("invoice", "stock_code", "description", "country"):
        df[col] = df[col].astype("string").str.strip()
    return df


def download(force: bool = False) -> Path:
    if RAW_PARQUET.exists() and not force:
        print(f"[download] {RAW_PARQUET.name} already present - skipping (use --force to rebuild)")
        return RAW_PARQUET
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = fetch_zip()
    df = read_workbook(zip_path)
    df.to_parquet(RAW_PARQUET, index=False)
    print(f"[download] wrote {len(df):,} rows -> {RAW_PARQUET}")
    return RAW_PARQUET
