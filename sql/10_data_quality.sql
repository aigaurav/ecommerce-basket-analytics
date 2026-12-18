-- =====================================================================
-- 10_data_quality.sql  -  reconciliation + assertions
--   dq_row_status : where every raw row went (must sum to raw count)
--   dq_checks     : named PASS/FAIL checks; the runner fails on any FAIL
-- =====================================================================

CREATE OR REPLACE TABLE dq_row_status AS
SELECT
    row_status,
    COUNT(*)                                          AS n_rows,
    COUNT(*) * 1.0 / SUM(COUNT(*)) OVER ()            AS share,
    SUM(line_amount)                                  AS amount
FROM stg_transactions
GROUP BY row_status
UNION ALL
SELECT 'excluded_exact_duplicate', SUM(duplicate_copies_dropped), NULL, NULL
FROM stg_transactions
ORDER BY n_rows DESC;

CREATE OR REPLACE TABLE dq_checks AS
SELECT * FROM (
    SELECT 'raw rows fully reconciled' AS check_name,
           (SELECT SUM(n_rows) FROM dq_row_status) = (SELECT COUNT(*) FROM raw_transactions) AS passed,
           CAST((SELECT SUM(n_rows) FROM dq_row_status) AS VARCHAR) || ' of '
             || CAST((SELECT COUNT(*) FROM raw_transactions) AS VARCHAR) AS detail
    UNION ALL
    SELECT 'voided sales and their cancellations pair 1:1 and net to zero',
           (SELECT COUNT(*) FILTER (WHERE row_status = 'excluded_voided_sale') = COUNT(*) FILTER (WHERE row_status = 'excluded_cancellation_of_voided_sale')
                   AND COALESCE(SUM(line_amount), 0) = 0
            FROM stg_transactions WHERE row_status LIKE 'excluded_%voided_sale'),
           CAST((SELECT COUNT(*) FROM stg_transactions WHERE row_status = 'excluded_voided_sale') AS VARCHAR) || ' pairs'
    UNION ALL
    SELECT 'fact_sales has no non-positive quantities or prices',
           NOT EXISTS (SELECT 1 FROM fact_sales WHERE quantity <= 0 OR unit_price <= 0), NULL
    UNION ALL
    SELECT 'fact_sales has no cancellation invoices',
           NOT EXISTS (SELECT 1 FROM fact_sales WHERE invoice_no LIKE 'C%'), NULL
    UNION ALL
    SELECT 'every fact_sales product exists in dim_product',
           NOT EXISTS (SELECT 1 FROM fact_sales s LEFT JOIN dim_product p USING (stock_code) WHERE p.stock_code IS NULL), NULL
    UNION ALL
    SELECT 'dim_customer key is unique',
           (SELECT COUNT(*) FROM dim_customer) = (SELECT COUNT(DISTINCT customer_id) FROM dim_customer), NULL
    UNION ALL
    SELECT 'dim_product key is unique',
           (SELECT COUNT(*) FROM dim_product) = (SELECT COUNT(DISTINCT stock_code) FROM dim_product), NULL
    UNION ALL
    SELECT 'fact_invoice revenue equals fact_sales revenue',
           ABS((SELECT SUM(basket_value) FROM fact_invoice) - (SELECT SUM(revenue) FROM fact_sales)) < 0.01, NULL
    UNION ALL
    SELECT 'RFM scores are all within 1..5',
           NOT EXISTS (SELECT 1 FROM rfm_scores
                       WHERE r_score NOT BETWEEN 1 AND 5 OR f_score NOT BETWEEN 1 AND 5 OR m_score NOT BETWEEN 1 AND 5), NULL
    UNION ALL
    SELECT 'every RFM customer has exactly one segment',
           (SELECT COUNT(*) FROM rfm_scores) = (SELECT SUM(n_customers) FROM rfm_segment_summary), NULL
    UNION ALL
    SELECT 'tied frequencies share one F score',
           NOT EXISTS (SELECT frequency FROM rfm_scores GROUP BY frequency HAVING COUNT(DISTINCT f_score) > 1), NULL
    UNION ALL
    SELECT 'basket metrics are valid probabilities',
           NOT EXISTS (SELECT 1 FROM mba_pairs
                       WHERE support_ab NOT BETWEEN 0 AND 1
                          OR confidence_a_to_b NOT BETWEEN 0 AND 1
                          OR confidence_b_to_a NOT BETWEEN 0 AND 1
                          OR support_ab > LEAST(support_a, support_b)), NULL
    UNION ALL
    SELECT 'lift is symmetric with confidence/support',
           NOT EXISTS (SELECT 1 FROM mba_pairs WHERE ABS(lift - confidence_a_to_b / support_b) > 1e-9), NULL
    UNION ALL
    SELECT 'cross-sell never recommends an already-bought product',
           NOT EXISTS (SELECT 1 FROM cross_sell_recommendations r
                       JOIN customer_product_history h
                         ON h.customer_id = r.customer_id AND h.stock_code = r.recommended_stock_code), NULL
    UNION ALL
    SELECT 'cross-sell targets only flagged segments',
           NOT EXISTS (SELECT 1 FROM cross_sell_recommendations r JOIN segment_playbook p USING (segment)
                       WHERE NOT p.is_cross_sell_target), NULL
    UNION ALL
    SELECT 'customers excluded from RFM (net revenue <= 0)',
           TRUE,
           CAST((SELECT COUNT(*) FROM dim_customer) - (SELECT COUNT(*) FROM rfm_scores) AS VARCHAR) || ' customers (info only)'
);
