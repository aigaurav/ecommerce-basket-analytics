-- =====================================================================
-- 08_cross_sell_targets.sql  -  turn rules + segments into a target list
--
--   1. eligible_customers : customers in segments flagged for cross-sell
--   2. owned              : what each of them already buys
--   3. candidates         : rules whose antecedent they own ...
--   4. not_owned          : ... and whose consequent they have never bought
--   5. scored             : best rule per (customer, product) + expected value
--   6. ranked             : top-N recommendations per customer (ROW_NUMBER)
--
-- Score = confidence x log(lift) x complement bonus, preferring true
-- complements over colour variants. Expected value = P(convert) x the
-- customer's typical spend on that product (median line revenue).
--
-- Outputs: cross_sell_recommendations, cross_sell_campaign_summary
-- =====================================================================

CREATE OR REPLACE TABLE cross_sell_recommendations AS
WITH params AS (SELECT * FROM analysis_params),
eligible_customers AS (
    SELECT r.customer_id, r.segment, r.r_score, r.f_score, r.m_score, r.monetary
    FROM rfm_scores r
    JOIN segment_playbook p USING (segment)
    WHERE p.is_cross_sell_target
),
usable_rules AS (
    SELECT r.*
    FROM mba_rules r
    CROSS JOIN params
    WHERE r.confidence >= params.min_rule_confidence
),
owned AS (
    SELECT h.customer_id, h.stock_code
    FROM customer_product_history h
    JOIN eligible_customers e USING (customer_id)
),
candidates AS (
    SELECT o.customer_id, ur.antecedent, ur.antecedent_desc, ur.consequent, ur.consequent_desc,
           ur.consequent_family, ur.confidence, ur.lift, ur.is_variant_pair
    FROM owned o
    JOIN usable_rules ur ON ur.antecedent = o.stock_code
),
not_owned AS (
    SELECT c.*
    FROM candidates c
    WHERE NOT EXISTS (
        SELECT 1 FROM customer_product_history h
        WHERE h.customer_id = c.customer_id AND h.stock_code = c.consequent
    )
),
consequent_value AS (               -- typical £ per order line for the recommended product
    SELECT stock_code, MEDIAN(revenue) AS median_line_revenue
    FROM fact_sales
    GROUP BY stock_code
),
scored AS (
    SELECT
        n.*,
        n.confidence * LN(n.lift) * CASE WHEN n.is_variant_pair THEN 0.6 ELSE 1.0 END AS rec_score,
        COUNT(*) OVER (PARTITION BY n.customer_id, n.consequent)                       AS n_supporting_rules
    FROM not_owned n
),
best_rule_per_product AS (          -- several owned items can point to the same product
    SELECT *
    FROM scored
    QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_id, consequent ORDER BY rec_score DESC, antecedent) = 1
),
ranked AS (
    SELECT
        b.*,
        ROW_NUMBER() OVER (PARTITION BY b.customer_id ORDER BY b.rec_score DESC, b.n_supporting_rules DESC, b.consequent) AS rec_rank
    FROM best_rule_per_product b
)
SELECT
    e.customer_id,
    e.segment,
    e.r_score, e.f_score, e.m_score,
    ROUND(e.monetary, 2)                                AS customer_monetary,
    r.rec_rank,
    r.consequent                                        AS recommended_stock_code,
    r.consequent_desc                                   AS recommended_product,
    r.consequent_family                                 AS recommended_family,
    r.antecedent                                        AS because_they_bought_code,
    r.antecedent_desc                                   AS because_they_bought,
    r.n_supporting_rules,
    ROUND(r.confidence, 4)                              AS confidence,
    ROUND(r.lift, 2)                                    AS lift,
    r.is_variant_pair,
    ROUND(r.rec_score, 4)                               AS rec_score,
    ROUND(cv.median_line_revenue, 2)                    AS typical_line_revenue,
    ROUND(r.confidence * cv.median_line_revenue, 2)     AS expected_value
FROM ranked r
JOIN eligible_customers e USING (customer_id)
JOIN consequent_value cv ON cv.stock_code = r.consequent
CROSS JOIN params p
WHERE r.rec_rank <= p.recs_per_customer
ORDER BY e.customer_id, r.rec_rank;

CREATE OR REPLACE TABLE cross_sell_campaign_summary AS
WITH by_segment AS (
    SELECT
        segment,
        COUNT(DISTINCT customer_id)                     AS customers_targeted,
        COUNT(*)                                        AS recommendations,
        AVG(confidence)                                 AS avg_confidence,
        AVG(lift)                                       AS avg_lift,
        SUM(expected_value)                             AS expected_revenue,
        AVG(CASE WHEN is_variant_pair THEN 0.0 ELSE 1 END) AS complement_share
    FROM cross_sell_recommendations
    GROUP BY segment
),
top_product AS (
    SELECT segment, recommended_product,
           ROW_NUMBER() OVER (PARTITION BY segment ORDER BY COUNT(*) DESC, recommended_product) AS rn
    FROM cross_sell_recommendations
    GROUP BY segment, recommended_product
)
SELECT
    p.segment_order,
    b.segment,
    s.n_customers                                       AS segment_size,
    b.customers_targeted,
    b.customers_targeted * 1.0 / s.n_customers          AS coverage,
    b.recommendations,
    b.avg_confidence,
    b.avg_lift,
    b.complement_share,
    b.expected_revenue,
    b.expected_revenue / b.customers_targeted           AS expected_revenue_per_customer,
    tp.recommended_product                              AS most_recommended_product,
    p.recommended_action
FROM by_segment b
JOIN rfm_segment_summary s USING (segment)
JOIN segment_playbook p    USING (segment)
LEFT JOIN top_product tp   ON tp.segment = b.segment AND tp.rn = 1
ORDER BY p.segment_order;
