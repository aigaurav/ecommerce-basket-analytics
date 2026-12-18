-- =====================================================================
-- 07_segment_insights.sql  -  how does each RFM segment shop?
--   segment_basket_profile  : basket size / value / timing per segment
--   segment_family_affinity : product-family revenue mix vs. the whole base
--                             (affinity index 100 = average, 150 = 1.5x)
--   segment_top_products    : best sellers inside each segment
-- =====================================================================

CREATE OR REPLACE TABLE segment_basket_profile AS
SELECT
    r.segment,
    COUNT(*)                                        AS n_baskets,
    COUNT(DISTINCT i.customer_id)                   AS n_customers,
    AVG(i.basket_value)                             AS avg_basket_value,
    MEDIAN(i.basket_value)                          AS median_basket_value,
    AVG(i.n_distinct_products)                      AS avg_distinct_items,
    AVG(CASE WHEN i.n_distinct_products >= 2 THEN 1.0 ELSE 0 END) AS multi_item_basket_rate,
    AVG(i.units)                                    AS avg_units,
    MODE(strftime(i.invoice_ts, '%a'))              AS most_common_weekday,
    MODE(EXTRACT(hour FROM i.invoice_ts))           AS most_common_hour
FROM fact_invoice i
JOIN rfm_scores r USING (customer_id)
GROUP BY r.segment;

CREATE OR REPLACE TABLE segment_family_affinity AS
WITH seg_family AS (
    SELECT r.segment, p.product_family, SUM(s.revenue) AS revenue
    FROM fact_sales s
    JOIN rfm_scores r  USING (customer_id)
    JOIN dim_product p USING (stock_code)
    GROUP BY r.segment, p.product_family
),
shares AS (
    SELECT
        segment,
        product_family,
        revenue,
        revenue / SUM(revenue) OVER (PARTITION BY segment)                AS segment_share,
        SUM(revenue) OVER (PARTITION BY product_family)
            / SUM(revenue) OVER ()                                        AS overall_share
    FROM seg_family
)
SELECT
    segment,
    product_family,
    revenue,
    segment_share,
    overall_share,
    100.0 * segment_share / NULLIF(overall_share, 0)                      AS affinity_index,
    RANK() OVER (PARTITION BY segment ORDER BY segment_share / NULLIF(overall_share, 0) DESC) AS affinity_rank
FROM shares
ORDER BY segment, affinity_rank;

CREATE OR REPLACE TABLE segment_top_products AS
WITH seg_prod AS (
    SELECT r.segment, s.stock_code, SUM(s.revenue) AS revenue, COUNT(DISTINCT s.customer_id) AS n_buyers
    FROM fact_sales s
    JOIN rfm_scores r USING (customer_id)
    GROUP BY r.segment, s.stock_code
)
SELECT sp.segment, sp.stock_code, p.description, sp.revenue, sp.n_buyers,
       ROW_NUMBER() OVER (PARTITION BY sp.segment ORDER BY sp.revenue DESC) AS rank_in_segment
FROM seg_prod sp
JOIN dim_product p USING (stock_code)
QUALIFY rank_in_segment <= 10
ORDER BY sp.segment, rank_in_segment;
