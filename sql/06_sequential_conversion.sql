-- =====================================================================
-- 06_sequential_conversion.sql  -  do rules convert ACROSS visits?
--
-- Same-basket confidence says "people who put A in the cart also put B".
-- For cross-sell campaigns the sharper question is: when a customer buys A
-- WITHOUT B, how often do they come back and buy B within N days?
-- That is the conversion a follow-up email/recommendation is trying to win.
--
-- For the top rules by lift:
--   eligible  = registered customers whose first A purchase did not include B
--               and who had never bought B before
--   converted = eligible customers who bought B within `conversion_window_days`
--   baseline  = share of ALL registered customers who ever bought B
--   uplift    = conversion_rate / baseline
-- =====================================================================

CREATE OR REPLACE TABLE customer_product_history AS
SELECT
    customer_id,
    stock_code,
    MIN(invoice_ts)                     AS first_bought_ts,
    MAX(invoice_ts)                     AS last_bought_ts,
    COUNT(DISTINCT invoice_no)          AS n_orders,
    SUM(quantity)                       AS units,
    SUM(revenue)                        AS revenue
FROM fact_sales
WHERE customer_id IS NOT NULL
GROUP BY customer_id, stock_code;

CREATE OR REPLACE TABLE rule_sequential_conversion AS
WITH params AS (SELECT * FROM analysis_params),
top_rules AS (
    SELECT r.antecedent, r.consequent, r.antecedent_desc, r.consequent_desc,
           r.confidence AS same_basket_confidence, r.lift, r.is_variant_pair
    FROM mba_rules r
    CROSS JOIN params
    QUALIFY ROW_NUMBER() OVER (ORDER BY r.lift DESC, r.confidence DESC, r.antecedent, r.consequent)
            <= params.top_rules_for_conversion
),
n_customers AS (SELECT COUNT(DISTINCT customer_id) AS n FROM customer_product_history),
eligible AS (
    SELECT
        tr.antecedent, tr.consequent,
        a.customer_id,
        a.first_bought_ts                AS a_ts,
        b.first_bought_ts                AS b_ts
    FROM top_rules tr
    JOIN customer_product_history a
      ON a.stock_code = tr.antecedent
    LEFT JOIN customer_product_history b
      ON b.customer_id = a.customer_id AND b.stock_code = tr.consequent
    -- never bought B on or before the first A purchase
    WHERE b.first_bought_ts IS NULL OR b.first_bought_ts > a.first_bought_ts
),
conversion AS (
    SELECT
        e.antecedent, e.consequent,
        COUNT(*)                                                         AS eligible_customers,
        COUNT(*) FILTER (
            WHERE e.b_ts <= e.a_ts + to_days(CAST(p.conversion_window_days AS INTEGER))
        )                                                                AS converted_customers,
        MEDIAN(date_diff('day', e.a_ts, e.b_ts)) FILTER (
            WHERE e.b_ts <= e.a_ts + to_days(CAST(p.conversion_window_days AS INTEGER))
        )                                                                AS median_days_to_convert
    FROM eligible e
    CROSS JOIN params p
    GROUP BY e.antecedent, e.consequent
),
baseline AS (
    SELECT stock_code, COUNT(*) * 1.0 / (SELECT n FROM n_customers) AS penetration
    FROM customer_product_history
    GROUP BY stock_code
)
SELECT
    tr.antecedent, tr.antecedent_desc,
    tr.consequent, tr.consequent_desc,
    tr.same_basket_confidence,
    tr.lift,
    tr.is_variant_pair,
    c.eligible_customers,
    c.converted_customers,
    c.converted_customers * 1.0 / NULLIF(c.eligible_customers, 0)            AS cross_visit_conversion_rate,
    c.median_days_to_convert,
    bl.penetration                                                          AS consequent_penetration,
    c.converted_customers * 1.0 / NULLIF(c.eligible_customers, 0)
        / NULLIF(bl.penetration, 0)                                         AS conversion_uplift
FROM top_rules tr
JOIN conversion c USING (antecedent, consequent)
JOIN baseline bl ON bl.stock_code = tr.consequent
ORDER BY cross_visit_conversion_rate DESC;
