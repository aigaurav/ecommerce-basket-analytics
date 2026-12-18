"""End-to-end tests of the SQL layer on synthetic data with planted structure."""

import math

import pandas as pd
import pytest

from basket_analytics import pipeline


def test_all_sql_files_run_in_order():
    names = [p.name for p in pipeline.sql_files()]
    assert names == sorted(names) and len(names) == 10


def test_data_quality_checks_all_pass(con):
    dq = con.execute("SELECT check_name, passed FROM dq_checks").df()
    assert dq["passed"].all(), dq[~dq["passed"]]


def test_every_raw_row_is_accounted_for(q, raw_df):
    (total,) = q("SELECT SUM(n_rows) FROM dq_row_status")[0]
    assert total == len(raw_df)


# ------------------------------------------------------------------ staging
def test_cleaning_rules(q):
    statuses = dict(q("SELECT row_status, n_rows FROM dq_row_status"))
    assert statuses["excluded_exact_duplicate"] == 25
    assert statuses["excluded_zero_or_negative_price"] >= 1
    assert statuses["excluded_non_product_code"] >= 1          # POSTAGE lines
    assert statuses["excluded_bad_debt_adjustment"] == 1
    assert statuses["excluded_stock_adjustment"] == 1
    assert q("SELECT COUNT(*) FROM fact_sales WHERE stock_code = 'POST'")[0][0] == 0


def test_full_cancellation_voids_the_sale(con):
    raw = pd.DataFrame([
        ("1", "11111", "BIG ORDER ITEM", 1000, pd.Timestamp("2011-01-01 10:00"), 2.0, "1", "UK"),
        ("C2", "11111", "BIG ORDER ITEM", -1000, pd.Timestamp("2011-01-01 10:12"), 2.0, "1", "UK"),
        ("3", "11111", "BIG ORDER ITEM", 5, pd.Timestamp("2011-02-01 10:00"), 2.0, "1", "UK"),
        ("C4", "11111", "BIG ORDER ITEM", -2, pd.Timestamp("2011-02-03 10:00"), 2.0, "1", "UK"),
    ], columns=["invoice", "stock_code", "description", "quantity", "invoice_date", "price", "customer_id", "country"])
    from basket_analytics.config import ROOT
    c = __import__("duckdb").connect()
    c.register("raw_transactions", raw)
    c.execute((ROOT / "sql" / "01_staging.sql").read_text())
    got = dict(c.execute("SELECT invoice_no, row_status FROM stg_transactions").fetchall())
    assert got == {"1": "excluded_voided_sale", "C2": "excluded_cancellation_of_voided_sale",
                   "3": "sale", "C4": "return"}   # partial return is kept as a refund


def test_guest_baskets_kept_for_mba_but_not_rfm(q):
    (guest_baskets,) = q("SELECT COUNT(*) FROM fact_invoice WHERE customer_id IS NULL")[0]
    assert guest_baskets > 0
    assert q("SELECT COUNT(*) FROM rfm_scores WHERE customer_id IS NULL")[0][0] == 0


# ------------------------------------------------------------------ RFM
def test_rfm_recency_matches_manual_calc(con):
    df = con.execute("SELECT customer_id, recency_days, frequency, monetary, analysis_date FROM rfm_scores").df()
    inv = con.execute("SELECT customer_id, invoice_ts, basket_value FROM fact_invoice WHERE customer_id IS NOT NULL").df()
    ret = con.execute("SELECT customer_id, refund_amount FROM fact_returns").df()
    (last_any,) = con.execute("SELECT MAX(invoice_ts) FROM fact_invoice").fetchone()   # snapshot uses all baskets
    snap = pd.Timestamp(last_any).normalize() + pd.Timedelta(days=1)
    exp = inv.groupby("customer_id").agg(last=("invoice_ts", "max"), f=("invoice_ts", "size"), m=("basket_value", "sum"))
    exp["m"] = exp["m"].astype(float) - ret.groupby("customer_id")["refund_amount"].sum().astype(float).reindex(exp.index).fillna(0)
    exp["r"] = (snap - exp["last"].dt.normalize()).dt.days
    merged = df.set_index("customer_id").join(exp)
    assert (merged["recency_days"] == merged["r"]).all()
    assert (merged["frequency"] == merged["f"]).all()
    assert (merged["monetary"].astype(float) - merged["m"]).abs().max() < 0.01


def test_rfm_scores_are_tie_safe_quintiles(q):
    # identical raw values must share a score, and score 1 must exist for each dimension
    for col, score in (("frequency", "f_score"), ("recency_days", "r_score"), ("monetary", "m_score")):
        assert q(f"SELECT COUNT(*) FROM (SELECT {col} FROM rfm_scores GROUP BY 1 HAVING COUNT(DISTINCT {score}) > 1)")[0][0] == 0
        assert q(f"SELECT MIN({score}), MAX({score}) FROM rfm_scores")[0] == (1, 5)


def test_rfm_scores_are_monotonic(q):
    # a better raw value never gets a worse score
    assert q("""SELECT COUNT(*) FROM rfm_scores a JOIN rfm_scores b
                ON a.frequency > b.frequency AND a.f_score < b.f_score""")[0][0] == 0
    assert q("""SELECT COUNT(*) FROM rfm_scores a JOIN rfm_scores b
                ON a.recency_days < b.recency_days AND a.r_score < b.r_score""")[0][0] == 0


def test_segments_are_exhaustive_and_known(q):
    known = {s for (s,) in q("SELECT segment FROM segment_playbook")}
    got = {s for (s,) in q("SELECT DISTINCT segment FROM rfm_scores")}
    assert got <= known
    assert q("SELECT COUNT(*) FROM rfm_scores WHERE segment IS NULL")[0][0] == 0
    (share,) = q("SELECT SUM(customer_share) FROM rfm_segment_summary")[0]
    assert math.isclose(share, 1.0)


def test_champions_outspend_lost(q):
    seg = dict(q("SELECT segment, avg_monetary FROM rfm_segment_summary"))
    if "Champions" in seg and "Lost" in seg:
        assert seg["Champions"] > seg["Lost"]


# ------------------------------------------------------------------ market basket
def _pandas_pair_metrics(con, a, b):
    baskets = con.execute("SELECT invoice_no, stock_code FROM mba_baskets").df()
    sets = baskets.groupby("invoice_no")["stock_code"].apply(set)
    n = len(sets)
    n_a = sum(a in s for s in sets)
    n_b = sum(b in s for s in sets)
    n_ab = sum(a in s and b in s for s in sets)
    return n_ab / n, n_ab / n_a, n_ab * n / (n_a * n_b)


def test_planted_complement_is_found_with_correct_metrics(con):
    row = con.execute("SELECT support_ab, confidence_a_to_b, lift, is_variant_pair FROM mba_pairs "
                      "WHERE item_a = '10001' AND item_b = '10002'").fetchone()
    assert row is not None, "planted bucket->spade pair not found"
    support, conf, lift = _pandas_pair_metrics(con, "10001", "10002")
    assert row[0] == pytest.approx(support)
    assert row[1] == pytest.approx(conf)
    assert row[2] == pytest.approx(lift)
    assert row[2] > 2 and row[3] is False


def test_planted_variants_are_flagged(q):
    (flag,) = q("SELECT is_variant_pair FROM mba_pairs WHERE item_a = '10003' AND item_b = '10004'")[0]
    assert flag is True


def test_rules_are_both_directions_of_pairs(q):
    (pairs,) = q("SELECT COUNT(*) FROM mba_pairs")[0]
    (rules,) = q("SELECT COUNT(*) FROM mba_rules")[0]
    assert rules == 2 * pairs


def test_conviction_formula(q):
    for conf, cs, conv in q("SELECT confidence, consequent_support, conviction FROM mba_rules WHERE confidence < 1"):
        assert conv == pytest.approx((1 - cs) / (1 - conf))


# ------------------------------------------------------------------ targeting
def test_recommendations_are_new_products_from_target_segments(q):
    assert q("""SELECT COUNT(*) FROM cross_sell_recommendations r
                JOIN customer_product_history h
                  ON h.customer_id = r.customer_id AND h.stock_code = r.recommended_stock_code""")[0][0] == 0
    assert q("""SELECT COUNT(*) FROM cross_sell_recommendations r JOIN segment_playbook p USING (segment)
                WHERE NOT p.is_cross_sell_target""")[0][0] == 0


def test_recommendation_ranks_are_dense_and_capped(q):
    bad = q("""SELECT customer_id FROM cross_sell_recommendations GROUP BY 1
               HAVING MAX(rec_rank) <> COUNT(*) OR COUNT(*) > 3 OR COUNT(DISTINCT recommended_stock_code) <> COUNT(*)""")
    assert bad == []


def test_customer_who_bought_bucket_only_gets_spade(con):
    cust = con.execute("""
        SELECT customer_id FROM customer_product_history GROUP BY 1
        HAVING BOOL_OR(stock_code = '10001') AND NOT BOOL_OR(stock_code = '10002')""").fetchall()
    targeted = {c for (c,) in con.execute("SELECT DISTINCT customer_id FROM cross_sell_recommendations").fetchall()}
    candidates = [c for (c,) in cust if c in targeted]
    if not candidates:
        pytest.skip("no eligible bucket-only customer in this synthetic draw")
    recs = {r for (r,) in con.execute(
        "SELECT recommended_stock_code FROM cross_sell_recommendations WHERE customer_id = ?", [candidates[0]]).fetchall()}
    assert "10002" in recs


# ------------------------------------------------------------------ KPIs & cohorts
def test_monthly_kpis_reconcile(q):
    (monthly,) = q("SELECT SUM(gross_revenue) FROM kpi_monthly")[0]
    (sales,) = q("SELECT SUM(revenue) FROM fact_sales")[0]
    assert float(monthly) == pytest.approx(float(sales))


def test_pareto_is_monotonic_and_ends_at_one(con):
    df = con.execute("SELECT cumulative_share FROM kpi_product_pareto ORDER BY revenue_rank").df()
    assert df["cumulative_share"].is_monotonic_increasing
    assert df["cumulative_share"].iloc[-1] == pytest.approx(1.0)


def test_cohort_month_zero_is_100_percent(q):
    assert q("SELECT MIN(retention_rate), MAX(retention_rate) FROM cohort_retention WHERE months_since_acquisition = 0")[0] == (1.0, 1.0)
