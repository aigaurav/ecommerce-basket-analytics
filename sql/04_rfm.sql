-- =====================================================================
-- 04_rfm.sql  -  multi-stage CTE pipeline for RFM scoring
--
--   Stage 1  snapshot        : analysis date = day after last transaction
--   Stage 2  customer_orders : per-customer purchase facts (sales)
--   Stage 3  customer_refunds: per-customer refunds (cancellations)
--   Stage 4  rfm_raw         : Recency (days), Frequency (orders), Monetary (net £)
--   Stage 5  rfm_scored      : 1-5 scores via PERCENT_RANK (tie-safe quintiles)
--   Stage 6  rfm_segmented   : 10 named segments from the R x FM grid
--
-- Why PERCENT_RANK instead of NTILE(5)?  ~27% of customers have exactly
-- one order. NTILE splits identical frequencies across buckets arbitrarily
-- (two one-time buyers could get F=1 and F=2, depending on row order).
-- PERCENT_RANK gives tied values the same rank, and the lowest tie group
-- always starts at 0 -> score 1. (CUME_DIST was tried first: it pushes a
-- large lowest-tie group to score 2, leaving F=1 empty.)
--   score = LEAST(5, 1 + FLOOR(5 * PERCENT_RANK()))
-- NTILE is still used for the monetary decile (no meaningful ties).
-- =====================================================================

CREATE OR REPLACE TABLE rfm_scores AS
WITH snapshot AS (
    SELECT CAST(MAX(invoice_ts) AS DATE) + 1 AS analysis_date
    FROM fact_invoice
),
customer_orders AS (
    SELECT
        customer_id,
        MAX(invoice_ts)                 AS last_order_ts,
        MIN(invoice_ts)                 AS first_order_ts,
        COUNT(DISTINCT invoice_no)      AS frequency,
        SUM(basket_value)               AS gross_revenue,
        AVG(basket_value)               AS avg_order_value,
        AVG(n_distinct_products)        AS avg_basket_size
    FROM fact_invoice
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
),
customer_refunds AS (
    SELECT customer_id, SUM(refund_amount) AS refunds
    FROM fact_returns
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
),
rfm_raw AS (
    SELECT
        o.customer_id,
        date_diff('day', CAST(o.last_order_ts AS DATE), s.analysis_date)     AS recency_days,
        date_diff('day', CAST(o.first_order_ts AS DATE), s.analysis_date)    AS tenure_days,
        o.frequency,
        o.gross_revenue - COALESCE(r.refunds, 0)                             AS monetary,
        o.gross_revenue,
        COALESCE(r.refunds, 0)                                               AS refunds,
        o.avg_order_value,
        o.avg_basket_size,
        s.analysis_date
    FROM customer_orders o
    CROSS JOIN snapshot s
    LEFT JOIN customer_refunds r USING (customer_id)
    -- Customers whose refunds wipe out their purchases have no positive
    -- value to segment; they are reported separately in data quality.
    WHERE o.gross_revenue - COALESCE(r.refunds, 0) > 0
),
rfm_scored AS (
    SELECT
        *,
        -- Recency: fewer days = better, so order DESC to give recent buyers a high rank
        CAST(LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY recency_days DESC))) AS INTEGER) AS r_score,
        CAST(LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY frequency)))         AS INTEGER) AS f_score,
        CAST(LEAST(5, 1 + FLOOR(5 * PERCENT_RANK() OVER (ORDER BY monetary)))          AS INTEGER) AS m_score,
        NTILE(10) OVER (ORDER BY monetary DESC, customer_id)                     AS monetary_decile,
        PERCENT_RANK() OVER (ORDER BY monetary)                                  AS monetary_percentile
    FROM rfm_raw
),
rfm_segmented AS (
    SELECT
        *,
        CAST(FLOOR((f_score + m_score) / 2.0 + 0.5) AS INTEGER)                   AS fm_score,
        CAST(r_score AS VARCHAR) || CAST(f_score AS VARCHAR) || CAST(m_score AS VARCHAR) AS rfm_cell,
        r_score + f_score + m_score                                               AS rfm_total
    FROM rfm_scored
)
SELECT
    customer_id,
    analysis_date,
    recency_days,
    tenure_days,
    frequency,
    ROUND(monetary, 2)          AS monetary,
    ROUND(gross_revenue, 2)     AS gross_revenue,
    ROUND(refunds, 2)           AS refunds,
    ROUND(avg_order_value, 2)   AS avg_order_value,
    ROUND(avg_basket_size, 1)   AS avg_basket_size,
    r_score, f_score, m_score, fm_score, rfm_cell, rfm_total,
    monetary_decile,
    monetary_percentile,
    -- Ordered, mutually exclusive rules over the R x FM grid.
    CASE
        WHEN r_score >= 4 AND fm_score >= 4                 THEN 'Champions'
        WHEN r_score >= 3 AND fm_score >= 3                 THEN 'Loyal Customers'
        WHEN r_score = 1  AND fm_score >= 4                 THEN 'Can''t Lose Them'
        WHEN r_score <= 2 AND fm_score >= 3                 THEN 'At Risk'
        WHEN r_score >= 4 AND frequency = 1                 THEN 'New Customers'
        WHEN r_score >= 4                                   THEN 'Potential Loyalists'
        WHEN r_score = 3                                    THEN 'Need Attention'
        WHEN r_score = 2                                    THEN 'About to Sleep'
        WHEN fm_score = 2                                   THEN 'Hibernating'
        ELSE 'Lost'
    END                         AS segment
FROM rfm_segmented;

-- ---------------------------------------------------------------------
-- Segment playbook: business meaning + the action each segment gets.
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE segment_playbook AS
SELECT * FROM (VALUES
    ('Champions',           1, 'Bought recently, often, and spend the most',          'Reward & upsell: early access, premium bundles, referral asks',        TRUE),
    ('Loyal Customers',     2, 'Regular buyers with solid spend',                      'Cross-sell complementary lines; loyalty tier',                         TRUE),
    ('Potential Loyalists', 3, 'Recent, repeat buyers with modest spend so far',       'Bundle offers built from high-lift pairs to grow basket size',         TRUE),
    ('New Customers',       4, 'First purchase was recent',                            'Onboarding series featuring the top "bought-together" pairs',          TRUE),
    ('Need Attention',      5, 'Mid recency, low-mid frequency/spend',                 'Time-limited cross-sell offer on what they already buy',               TRUE),
    ('At Risk',             6, 'Used to buy often/spend well, gone quiet',             'Win-back with personalised complements + incentive',                   TRUE),
    ('Can''t Lose Them',    7, 'Top historic value, long time since last order',       'High-touch win-back: account manager call, best-seller restock alert', TRUE),
    ('About to Sleep',      8, 'Below-average recency and value',                      'Low-cost reactivation email; popular bundles',                         FALSE),
    ('Hibernating',         9, 'Long gone, low value',                                 'Include only in broad seasonal campaigns',                             FALSE),
    ('Lost',               10, 'Lowest recency, frequency and spend',                  'Suppress from paid channels',                                          FALSE)
) AS t(segment, segment_order, description, recommended_action, is_cross_sell_target);

CREATE OR REPLACE TABLE rfm_segment_summary AS
WITH seg AS (
    SELECT
        segment,
        COUNT(*)                        AS n_customers,
        AVG(recency_days)               AS avg_recency_days,
        AVG(frequency)                  AS avg_frequency,
        AVG(monetary)                   AS avg_monetary,
        MEDIAN(monetary)                AS median_monetary,
        SUM(monetary)                   AS total_monetary,
        AVG(avg_order_value)            AS avg_order_value,
        AVG(avg_basket_size)            AS avg_basket_size
    FROM rfm_scores
    GROUP BY segment
)
SELECT
    p.segment_order,
    s.segment,
    s.n_customers,
    s.n_customers * 1.0 / SUM(s.n_customers) OVER ()       AS customer_share,
    s.total_monetary,
    s.total_monetary / SUM(s.total_monetary) OVER ()       AS revenue_share,
    s.avg_recency_days,
    s.avg_frequency,
    s.avg_monetary,
    s.median_monetary,
    s.avg_order_value,
    s.avg_basket_size,
    p.description,
    p.recommended_action,
    p.is_cross_sell_target
FROM seg s
JOIN segment_playbook p USING (segment)
ORDER BY p.segment_order;

-- R x F grid (for the heatmap): customer counts and avg monetary per cell
CREATE OR REPLACE TABLE rfm_grid AS
SELECT r_score, f_score, COUNT(*) AS n_customers, AVG(monetary) AS avg_monetary
FROM rfm_scores
GROUP BY r_score, f_score
ORDER BY r_score, f_score;
