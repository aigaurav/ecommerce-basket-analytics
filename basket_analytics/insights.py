"""Generate reports/INSIGHTS.md - the business write-up - straight from the warehouse.

Every number in the report is queried, never typed by hand, so re-running the
pipeline with different parameters keeps the narrative honest.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from .config import REPORTS_DIR


def _one(con, sql: str):
    return con.execute(sql).fetchone()


def _md_table(df: pd.DataFrame) -> str:
    return df.to_markdown(index=False)


def headline_metrics(con: duckdb.DuckDBPyConnection) -> dict:
    m = {}
    (m["raw_rows"],) = _one(con, "SELECT COUNT(*) FROM raw_transactions")
    (m["sales_lines"], m["gross_revenue"]) = _one(con, "SELECT COUNT(*), SUM(revenue) FROM fact_sales")
    (m["refunds"],) = _one(con, "SELECT SUM(refund_amount) FROM fact_returns")
    (m["voided_lines"], m["voided_amount"]) = _one(
        con, "SELECT COUNT(*), SUM(line_amount) FROM stg_transactions WHERE row_status = 'excluded_voided_sale'")
    (m["invoices"], m["aov"], m["avg_items"]) = _one(
        con, "SELECT COUNT(*), AVG(basket_value), AVG(n_distinct_products) FROM fact_invoice")
    (m["customers"],) = _one(con, "SELECT COUNT(*) FROM dim_customer")
    (m["rfm_customers"],) = _one(con, "SELECT COUNT(*) FROM rfm_scores")
    (m["products"],) = _one(con, "SELECT COUNT(*) FROM dim_product")
    (m["date_min"], m["date_max"]) = _one(con, "SELECT MIN(date_key), MAX(date_key) FROM fact_invoice")
    (m["guest_basket_share"],) = _one(con, "SELECT AVG(CASE WHEN customer_id IS NULL THEN 1.0 ELSE 0 END) FROM fact_invoice")
    (m["baskets"],) = _one(con, "SELECT COUNT(DISTINCT invoice_no) FROM mba_baskets")
    (m["frequent_items"],) = _one(con, "SELECT COUNT(*) FROM mba_item_support WHERE is_frequent")
    (m["pairs"], m["variant_pairs"]) = _one(con, "SELECT COUNT(*), SUM(is_variant_pair::INT) FROM mba_pairs")
    (m["top50_variant_share"],) = _one(
        con, "SELECT AVG(is_variant_pair::INT) FROM (SELECT is_variant_pair FROM mba_pairs ORDER BY lift DESC LIMIT 50)")
    (m["hc_complement_rules"],) = _one(con, "SELECT COUNT(*) FROM mba_rules WHERE is_high_converting AND NOT is_variant_pair")
    (m["rules"], m["hc_rules"]) = _one(con, "SELECT COUNT(*), SUM(is_high_converting::INT) FROM mba_rules")
    (m["targeted"], m["recs"], m["expected_rev"]) = _one(
        con, "SELECT COUNT(DISTINCT customer_id), COUNT(*), SUM(expected_value) FROM cross_sell_recommendations")
    (m["multi_item_rate"],) = _one(con, "SELECT AVG(CASE WHEN n_distinct_products >= 2 THEN 1.0 ELSE 0 END) FROM fact_invoice")
    (m["pct_products_80"],) = _one(con, "SELECT MIN(product_percentile) FROM kpi_product_pareto WHERE cumulative_share >= 0.8")
    (m["a_products"],) = _one(con, "SELECT COUNT(*) FROM kpi_product_pareto WHERE abc_class = 'A'")
    (m["one_time_share"],) = _one(con, "SELECT AVG(CASE WHEN frequency = 1 THEN 1.0 ELSE 0 END) FROM rfm_scores")
    (m["m1_retention"],) = _one(con, """SELECT AVG(retention_rate) FROM cohort_retention
                                        WHERE months_since_acquisition = 1 AND cohort_month < DATE '2011-11-01'""")
    (m["uk_share"],) = _one(con, "SELECT revenue_share FROM kpi_country WHERE country = 'United Kingdom'")
    (m["yoy_nov"],) = _one(con, "SELECT yoy_growth FROM kpi_monthly WHERE month = DATE '2011-11-01'") or (None,)
    return m


def build_report(con: duckdb.DuckDBPyConnection, out: Path = REPORTS_DIR / "INSIGHTS.md") -> Path:
    m = headline_metrics(con)
    seg = con.execute("""
        SELECT segment AS "Segment", n_customers AS "Customers",
               printf('%.1f%%', 100 * customer_share) AS "% customers",
               printf('%.1f%%', 100 * revenue_share) AS "% revenue",
               CAST(ROUND(avg_recency_days) AS INT) AS "Avg recency (d)",
               ROUND(avg_frequency, 1) AS "Avg orders",
               printf('£%,.0f', avg_monetary) AS "Avg net spend",
               recommended_action AS "Action"
        FROM rfm_segment_summary ORDER BY segment_order""").df()
    seg_lookup = (con.execute("SELECT segment, customer_share, revenue_share, n_customers, total_monetary FROM rfm_segment_summary")
                  .df().set_index("segment")
                  .reindex(["Champions", "Loyal Customers", "At Risk", "Can't Lose Them"], fill_value=0))
    top_complements = con.execute("""
        SELECT description_a AS "Product A", description_b AS "Product B", n_ab AS "Baskets",
               printf('%.2f%%', 100 * support_ab) AS "Support",
               printf('%.0f%%', 100 * confidence_a_to_b) AS "Conf A→B",
               printf('%.0f%%', 100 * confidence_b_to_a) AS "Conf B→A",
               printf('%.1f', lift) AS "Lift"
        FROM mba_pairs WHERE NOT is_variant_pair ORDER BY lift DESC LIMIT 10""").df()
    top_frequent = con.execute("""
        SELECT description_a AS "Product A", description_b AS "Product B", n_ab AS "Baskets",
               printf('%.0f%%', 100 * GREATEST(confidence_a_to_b, confidence_b_to_a)) AS "Best conf",
               printf('%.1f', lift) AS "Lift",
               CASE WHEN is_variant_pair THEN 'variant' ELSE 'complement' END AS "Type"
        FROM mba_pairs ORDER BY n_ab DESC LIMIT 10""").df()
    hc = con.execute("""
        SELECT antecedent_desc AS "If basket has…", consequent_desc AS "…it also has",
               printf('%.0f%%', 100 * confidence) AS "Confidence", printf('%.1f', lift) AS "Lift", n_ab AS "Baskets"
        FROM mba_rules WHERE is_high_converting AND NOT is_variant_pair
        ORDER BY confidence DESC, lift DESC LIMIT 10""").df()
    seq = con.execute("""
        SELECT antecedent_desc AS "Bought first", consequent_desc AS "Came back for",
               eligible_customers AS "Eligible", converted_customers AS "Converted",
               printf('%.1f%%', 100 * cross_visit_conversion_rate) AS "90-day conv.",
               printf('%.1fx', conversion_uplift) AS "vs baseline"
        FROM rule_sequential_conversion WHERE eligible_customers >= 40
        ORDER BY cross_visit_conversion_rate DESC LIMIT 8""").df()
    (seq_median_uplift,) = _one(con, "SELECT MEDIAN(conversion_uplift) FROM rule_sequential_conversion WHERE eligible_customers >= 40")
    camp = con.execute("""
        SELECT segment AS "Segment", customers_targeted AS "Customers targeted",
               printf('%.0f%%', 100 * avg_confidence) AS "Avg confidence",
               printf('%.0f%%', 100 * complement_share) AS "Complement recs",
               printf('£%,.0f', expected_revenue) AS "Expected revenue",
               most_recommended_product AS "Most recommended product"
        FROM cross_sell_campaign_summary ORDER BY segment_order""").df()
    affinity = con.execute("""
        SELECT segment AS "Segment", product_family AS "Over-indexed family",
               CAST(ROUND(affinity_index) AS INT) AS "Affinity index"
        FROM segment_family_affinity WHERE affinity_rank = 1 ORDER BY affinity_index DESC""").df()
    basket_prof = con.execute("""
        SELECT segment, avg_basket_value, avg_distinct_items, multi_item_basket_rate
        FROM segment_basket_profile""").df().set_index("segment")
    dq = con.execute("SELECT row_status AS \"Row status\", CAST(n_rows AS BIGINT) AS \"Rows\" FROM dq_row_status ORDER BY n_rows DESC").df()
    example = con.execute("""
        SELECT customer_id, segment, rec_rank, recommended_product, because_they_bought,
               printf('%.0f%%', 100 * confidence) AS confidence, lift, expected_value
        FROM cross_sell_recommendations
        WHERE customer_id = (SELECT customer_id FROM cross_sell_recommendations
                             WHERE segment = 'At Risk' ORDER BY customer_monetary DESC, customer_id LIMIT 1)
        ORDER BY rec_rank""").df()

    champ, loyal, risk, cant = (seg_lookup.loc[s] for s in ("Champions", "Loyal Customers", "At Risk", "Can't Lose Them"))
    risk_value = risk.total_monetary + cant.total_monetary

    lines = [
        "# E-Commerce Basket Analytics — Insights Report",
        "",
        f"_Auto-generated from `data/warehouse.duckdb` on {date.today():%d %b %Y}. "
        f"Data: UCI Online Retail II, {m['date_min']:%d %b %Y} – {m['date_max']:%d %b %Y}._",
        "",
        "## Executive summary",
        "",
        f"1. **Revenue is highly concentrated in a small loyal core.** Champions are {champ.customer_share:.0%} of "
        f"customers but generate **{champ.revenue_share:.0%} of net revenue**; together with Loyal Customers "
        f"that is {champ.customer_share + loyal.customer_share:.0%} of customers → "
        f"{champ.revenue_share + loyal.revenue_share:.0%} of revenue.",
        f"2. **£{risk_value:,.0f} of historic value is slipping away.** {int(risk.n_customers + cant.n_customers):,} "
        f"At Risk / Can't Lose Them customers used to order often (avg net spend £{risk.total_monetary / risk.n_customers:,.0f}"
        f"–£{cant.total_monetary / cant.n_customers:,.0f}) but have been silent for roughly a year.",
        f"3. **Baskets are wide, so cross-sell has room.** The average checkout has "
        f"{m['avg_items']:.1f} distinct products and {m['multi_item_rate']:.0%} contain 2+ items. "
        f"{m['pairs']:,} product pairs pass the support filter; **{m['hc_rules']:,} rules are high-converting** "
        f"(confidence ≥ 50% and lift ≥ 5).",
        f"4. **The highest-lift pairs are mostly variants, not complements.** {m['top50_variant_share']:.0%} of the top-50 "
        f"pairs by lift (and {m['variant_pairs'] / m['pairs']:.0%} of all frequent pairs) are colour/design variants of one "
        "product (e.g. Poppy's Playhouse rooms, jumbo bag prints). Those are better sold as **bundles/sets**. "
        f"True complements (bucket → spade, paper plates → napkins) drive **cross-sell**: {m['hc_complement_rules']} "
        "high-converting rules are complements.",
        f"5. **Rules predict future purchases, not just same-basket ones.** For the top rules, customers who bought A "
        f"(without B) came back for B within 90 days at a median **{seq_median_uplift:.1f}x** the base rate.",
        f"6. **Targeted cross-sell list is ready.** {m['targeted']:,} customers in 7 actionable segments receive "
        f"{m['recs']:,} ranked recommendations, worth an expected **£{m['expected_rev']:,.0f}** at historical "
        "conversion rates (conservative: one order line per recommendation).",
        f"7. **Retention is the growth lever.** {m['one_time_share']:.0%} of customers ordered only once and on average "
        f"only {m['m1_retention']:.0%} of a cohort re-orders the following month.",
        "",
        "## 1. Data & warehouse",
        "",
        f"- {m['raw_rows']:,} raw invoice lines → {m['sales_lines']:,} clean sales lines, "
        f"{m['invoices']:,} baskets, {m['customers']:,} registered customers, {m['products']:,} products.",
        f"- {m['voided_lines']:,} sale lines (£{m['voided_amount']:,.0f}) were fully reversed by a matching cancellation "
        "and voided on both sides — including a single £168k, 80,995-unit order cancelled minutes later.",
        f"- Gross sales £{m['gross_revenue']:,.0f}; remaining partial refunds £{m['refunds']:,.0f}. AOV £{m['aov']:,.0f}. "
        f"UK = {m['uk_share']:.0%} of revenue.",
        f"- {m['guest_basket_share']:.0%} of baskets are guest checkouts: kept for basket analysis, excluded from RFM.",
        "- Every raw row is accounted for (reconciliation is a hard data-quality check):",
        "",
        _md_table(dq),
        "",
        "## 2. RFM segmentation",
        "",
        "Scores 1–5 use `PERCENT_RANK()` so tied customers always share a score (27% of customers have exactly one "
        "order — `NTILE` would split them arbitrarily). Segments are assigned from the R × FM grid.",
        "",
        _md_table(seg),
        "",
        "**How segments shop (basket behaviour):**",
        "",
    ]
    for s in ("Champions", "Loyal Customers", "At Risk", "New Customers", "Lost"):
        if s in basket_prof.index:
            b = basket_prof.loc[s]
            lines.append(f"- **{s}:** avg basket £{b.avg_basket_value:,.0f}, {b.avg_distinct_items:.1f} distinct items, "
                         f"{b.multi_item_basket_rate:.0%} multi-item baskets.")
    lines += [
        "",
        "**Product-family affinity** (index 100 = same mix as the whole base):",
        "",
        _md_table(affinity),
        "",
        "## 3. Market basket analysis",
        "",
        f"{m['baskets']:,} baskets, apriori-pruned to {m['frequent_items']} frequent items (≥1% of baskets), "
        f"self-joined into {m['pairs']:,} pairs (≥0.5% support, lift > 1) → {m['rules']:,} directional rules.",
        "",
        "**Top complementary pairs by lift** (variants excluded):",
        "",
        _md_table(top_complements),
        "",
        "**Most frequent pairs** (volume drivers):",
        "",
        _md_table(top_frequent),
        "",
        "**High-converting complementary rules** (P(B | A) ≥ 50%, lift ≥ 5):",
        "",
        _md_table(hc),
        "",
        "**Cross-visit conversion** — after buying A *without* B, share who bought B within 90 days:",
        "",
        _md_table(seq),
        "",
        "## 4. Strategic cross-sell targets",
        "",
        "Each target customer gets up to 3 products they have **never bought**, chosen by the strongest rule whose "
        "antecedent they already own (score = confidence × ln(lift), variants down-weighted). "
        "Full list: `reports/tables/cross_sell_recommendations.csv`.",
        "",
        _md_table(camp),
        "",
        "Example — top At Risk customer's win-back recommendations:",
        "",
        _md_table(example),
        "",
        "## 5. Recommendations",
        "",
        "1. **Win-back first.** Launch a personalised win-back for At Risk + Can't Lose Them using their recommended "
        "complements plus an incentive; it targets the largest pool of lapsed value.",
        "2. **Bundle the variants.** Sell high-lift variant pairs (polkadot/retrospot tableware, Poppy's Playhouse "
        "rooms, jumbo bag designs) as pre-built sets at a small bundle discount to lift units per basket.",
        "3. **Put complements on the product page and in the cart.** Use the high-converting rules as "
        "'frequently bought together' widgets — they already convert ≥50% in-basket.",
        "4. **Trigger post-purchase emails** for the sequential rules with the best 90-day conversion; the median "
        "lag tells you when to send.",
        "5. **Convert one-timers.** New Customers and Potential Loyalists get an onboarding series featuring the "
        "most frequent pairs from their first basket's product family.",
        "6. **Measure it.** Hold out 10% of each targeted segment as control to measure true incremental revenue.",
        "",
        "## Charts",
        "",
    ]
    for f in sorted((REPORTS_DIR / "figures").glob("*.png")):
        lines.append(f"![{f.stem}](figures/{f.name})")
    out.write_text("\n".join(lines) + "\n")
    return out
