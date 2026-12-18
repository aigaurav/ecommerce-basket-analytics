# E-commerce Basket Analytics

Which customers should receive a cross-sell offer, and which product belongs in it? This DuckDB pipeline combines purchase recency, frequency and value with product-pair lift across 1.07 million retail invoice lines.

[Headline findings](#headline-findings) · [The SQL, stage by stage](#the-sql-stage-by-stage) · [Run it](#run-it)

![RFM segments](reports/figures/02_rfm_segments.png)

| | |
|---|---|
| **Data** | [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii): 1,067,371 invoice lines, UK online gift retailer, Dec 2009 – Dec 2011 (CC BY 4.0) |
| **Stack** | SQL (DuckDB) · Python (I/O only) · Streamlit + Plotly dashboard · Matplotlib report · pytest · GitHub Actions |
| **Runtime** | Full rebuild of all 10 SQL stages on 1M rows: **~2.5 s** on an M2 MacBook Air |
| **Quality** | 16 SQL data-quality assertions run on every build (100% raw-row reconciliation) + 24 pytest tests |

---

## Headline findings

Full write-up: **[reports/INSIGHTS.md](reports/INSIGHTS.md)** (generated from the warehouse, so every number is queried).

1. **26% of customers (Champions) generate 71% of net revenue.** Champions plus Loyal Customers are 47% of customers and 86% of revenue.
2. **£1.64M of historic value is at risk.** 895 *At Risk* / *Can't Lose Them* customers who used to order often have gone quiet for about a year.
3. **Baskets are wide.** The average checkout holds 25 distinct products, and 92% hold 2 or more. **2,231 frequent pairs → 4,462 rules, of which 271 are high-converting** (confidence ≥ 50%, lift ≥ 5).
4. **96% of the top-50 pairs by lift are colour/design variants** (pink + blue polkadot cup, Poppy's Playhouse rooms). Sell those as **bundles**. Use true complements (seaside bucket → beach spade, lift 50; paper plates → napkins, 69% confidence) for **cross-sell**.
5. **The rules predict later purchases too.** A customer who bought A without B returns for B within 90 days at up to **5.7× the base rate** (jumbo bag apples → pears: 25%).
6. **The cross-sell list is ready to use.** 4,278 customers in 7 actionable segments receive 12,602 recommendations of products they have **never bought**, worth an expected **£73k**.

| Strongest complements | Cross-sell value by segment |
|---|---|
| ![](reports/figures/04_top_complement_pairs.png) | ![](reports/figures/07_cross_sell_by_segment.png) |
| ![](reports/figures/05_rules_scatter.png) | ![](reports/figures/03_rf_heatmap.png) |
| ![](reports/figures/01_monthly_revenue.png) | ![](reports/figures/06_cohort_retention.png) |

---

## Architecture

```mermaid
flowchart LR
    A[UCI zip<br/>1.07M rows] -->|download.py<br/>checksum + Parquet| B[(raw_transactions)]
    B --> S1[01_staging<br/>dedupe · classify · void reversed orders]
    S1 --> S2[02_schema<br/>star schema]
    S2 --> S3[03_kpis]
    S2 --> S4[04_rfm]
    S2 --> S5[05_market_basket]
    S5 --> S6[06_sequential_conversion]
    S4 --> S7[07_segment_insights]
    S4 & S5 & S6 --> S8[08_cross_sell_targets]
    S2 --> S9[09_cohort_retention]
    S8 --> S10[10_data_quality<br/>16 assertions]
    S10 --> O1[reports/tables/*.csv]
    S10 --> O2[reports/INSIGHTS.md + figures]
    S10 --> O3[Streamlit dashboard]
```

All analytics logic lives in plain SQL files under [`sql/`](sql/), executed in order. Python only loads the raw data,
writes a one-row `analysis_params` table (thresholds are read *in SQL*, not string-templated), enforces the
data-quality checks and exports results.

### Star schema

```mermaid
erDiagram
    dim_customer ||--o{ fact_invoice : places
    dim_customer ||--o{ fact_sales : buys
    dim_product  ||--o{ fact_sales : "sold as"
    dim_product  ||--o{ fact_returns : "returned as"
    fact_invoice ||--|{ fact_sales : contains
    dim_date     ||--o{ fact_invoice : "on"
    dim_customer {
        varchar customer_id PK
        varchar country
        date acquisition_month
        decimal net_revenue
    }
    dim_product {
        varchar stock_code PK
        varchar description
        varchar product_family
        varchar product_type
        varchar price_band
    }
    fact_invoice {
        varchar invoice_no PK
        varchar customer_id FK
        int n_distinct_products
        decimal basket_value
    }
    fact_sales {
        varchar invoice_no FK
        varchar stock_code FK
        int quantity
        decimal revenue
    }
    fact_returns {
        varchar invoice_no
        varchar stock_code FK
        decimal refund_amount
    }
    dim_date {
        date date_key PK
        int year
        bool is_weekend
    }
```

---

## The SQL, stage by stage

| File | What it does | Techniques |
|---|---|---|
| [`01_staging.sql`](sql/01_staging.sql) | Types, dedupes and classifies every raw row. Matches each cancellation 1:1 to the sale it fully reverses and voids both | `COUNT/ROW_NUMBER OVER (PARTITION BY …)`, regex product-code rules, anti-join |
| [`02_schema.sql`](sql/02_schema.sql) | Star schema; canonical product names; derived product family/type/line | `CREATE MACRO`, mode-by-window, `generate_series` calendar |
| [`03_kpis.sql`](sql/03_kpis.sql) | Monthly trend, country league, ABC/Pareto | `LAG` (MoM, YoY), rolling `AVG … ROWS BETWEEN`, running `SUM`, `DENSE_RANK`, named `WINDOW` |
| [`04_rfm.sql`](sql/04_rfm.sql) | **6-stage CTE RFM pipeline** → 10 named segments + playbook | `PERCENT_RANK`, `NTILE`, `CROSS JOIN` snapshot, ordered `CASE` grid |
| [`05_market_basket.sql`](sql/05_market_basket.sql) | Apriori-pruned pair mining; support/confidence/lift/leverage/conviction/Jaccard; variant detection | Self-join `a.item < b.item`, `UNION ALL` rule directions, list lambdas, Jaro-Winkler |
| [`06_sequential_conversion.sql`](sql/06_sequential_conversion.sql) | Do rules convert **across visits** within 90 days? | `QUALIFY`, `FILTER (WHERE …)`, conditional `MEDIAN` |
| [`07_segment_insights.sql`](sql/07_segment_insights.sql) | Basket profile and product-family affinity index per segment | Partitioned share-of-total windows, `MODE` |
| [`08_cross_sell_targets.sql`](sql/08_cross_sell_targets.sql) | Turns rules + segments into top-3 never-bought recommendations per customer with expected value | `NOT EXISTS` anti-join, dedupe-by-`QUALIFY`, `ROW_NUMBER` ranking |
| [`09_cohort_retention.sql`](sql/09_cohort_retention.sql) | Monthly acquisition cohorts | `FIRST_VALUE`, `date_diff('month', …)` |
| [`10_data_quality.sql`](sql/10_data_quality.sql) | Reconciliation + 16 PASS/FAIL checks; the build fails on any FAIL | Scalar subqueries, invariants (lift = conf / support_B) |

### Excerpt: tie-safe RFM scoring (04_rfm.sql)

```sql
rfm_scored AS (
    SELECT *,
        CAST(LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY recency_days DESC))) AS INTEGER) AS r_score,
        CAST(LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY frequency)))         AS INTEGER) AS f_score,
        CAST(LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY monetary)))          AS INTEGER) AS m_score,
        NTILE(10) OVER (ORDER BY monetary DESC, customer_id)                                       AS monetary_decile
    FROM rfm_raw
)
```

28% of customers have exactly one order. `NTILE(5)` would split identical frequencies across buckets
depending on row order. `CUME_DIST` (tried first) pushes the whole tie group to F=2 and leaves F=1 empty.
`PERCENT_RANK` gives ties one score and starts the lowest group at 1. A data-quality check enforces this.

### Excerpt: pair mining with apriori pruning (05_market_basket.sql)

```sql
pair_counts AS (                  -- every unordered pair per basket
    SELECT a.stock_code AS item_a, b.stock_code AS item_b,
           COUNT(*) AS n_ab,
           SUM(a.line_revenue + b.line_revenue) AS pair_line_revenue
    FROM frequent_lines a
    JOIN frequent_lines b
      ON a.invoice_no = b.invoice_no
     AND a.stock_code < b.stock_code
    GROUP BY a.stock_code, b.stock_code
)
-- lift = n_ab * N / (n_a * n_b),  confidence(A→B) = n_ab / n_a
```

---

## Decisions worth explaining

- **Voiding reversed orders.** Customer 16446 ordered 80,995 paper-craft kits (£168k) and cancelled 12 minutes later.
  Netting only at customer level would still let that order dominate product rankings, family mix and basket pairs.
  5,990 sale lines (£546k) are matched 1:1 to their cancellation (same customer, product, price and quantity) and
  voided on both sides. Partial returns stay in as refunds.
- **Guest checkouts.** 7% of baskets have no customer ID. They are valid baskets for pair mining but cannot be
  segmented, so they are kept in the basket analysis and left out of RFM and targeting.
- **Variants vs complements.** High lift alone is a trap: nearly all of the top-50 pairs are the same product in a
  different colour. Variants are detected with shared product type, product line, a shared head-noun bigram, word
  Jaccard ≥ 0.5 or Jaro-Winkler ≥ 0.9. Cross-sell scoring down-weights them (×0.6).
- **Bulk outlier invoices.** 246 invoices with more than 250 distinct products (wholesale restocks) are excluded from
  pair mining only.
- **Conservative expected value.** Expected value is confidence × the median order-line value of the product, i.e.
  one line per recommendation. The baseline for sequential uplift is all-time penetration, which understates uplift.

## Limitations & next steps

- Expected revenue assumes historical confidence carries over to a prompted customer. Validate it with a holdout
  (10% control per segment) before booking it.
- The product taxonomy is keyword-based because the source has no category field.
- RFM is a single snapshot. Scoring two snapshots would give a segment migration matrix.

---

## Run it

```bash
make setup        # venv + dependencies
make all          # download (45 MB) → build warehouse → charts + INSIGHTS.md
make dashboard    # http://localhost:8501 (restart it after a rebuild)
make test         # 24 tests on synthetic data (no download needed)
```

Or step by step:

```bash
python main.py download                      # fetch, verify SHA-256, convert to Parquet
python main.py build                         # sql/01..10 → data/warehouse.duckdb, DQ checks, CSV exports
python main.py report                        # reports/figures/*.png + reports/INSIGHTS.md
python main.py query "SELECT * FROM rfm_segment_summary"
python main.py build --min-pair-support 0.01 # re-run with different thresholds
python main.py all --synthetic               # whole pipeline on generated data (separate DB)
```

**Dashboard tabs:** Overview KPIs · RFM segments (with customer lookup) · Market basket (filter rules by lift,
confidence, type and product) · Cross-sell targets (downloadable CSV per segment) · Cohorts · SQL explorer
(read-only, against any warehouse table).

## Project layout

```
├── sql/                     # 01..10 – all analytics logic
├── basket_analytics/
│   ├── download.py          # fetch + checksum + Parquet
│   ├── pipeline.py          # runs SQL, enforces DQ, exports
│   ├── charts.py            # report figures
│   ├── insights.py          # generates reports/INSIGHTS.md from queries
│   ├── synthetic.py         # data with planted patterns for tests/CI
│   └── config.py            # paths + analysis parameters
├── dashboard/app.py         # Streamlit
├── reports/
│   ├── INSIGHTS.md
│   ├── figures/             # 8 PNGs
│   └── tables/              # 17 CSV exports (incl. cross_sell_recommendations.csv)
├── tests/                   # 24 pytest tests
├── main.py                  # CLI
└── Makefile
```

## Résumé summary

> **E-Commerce Basket Analytics | Data Analytics & SQL**
> - Wrote multi-stage SQL CTEs and window functions (`PERCENT_RANK`, `NTILE`, `LAG`, `FIRST_VALUE`) to compute tie-safe RFM scores for 5.8k customers across 1M+ transaction records, segmenting them into 10 actionable groups.
> - Ran Market Basket Analysis with self-joins and grouping over a star schema: mined 2,231 frequent product pairs (support, confidence, lift, conviction), found 271 high-converting rules, and separated true complements from colour variants.
> - Turned the schema into cross-sell targets: 12.6k ranked never-bought recommendations for 4.3k customers in 7 segments (≈£73k expected revenue), plus a £1.6M at-risk win-back pool.

---

Data: Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D
