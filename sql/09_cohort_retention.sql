-- =====================================================================
-- 09_cohort_retention.sql  -  monthly acquisition cohorts
--   cohort_retention : % of each cohort active N months after acquisition
-- =====================================================================

CREATE OR REPLACE TABLE cohort_retention AS
WITH activity AS (
    SELECT DISTINCT
        i.customer_id,
        c.acquisition_month                                         AS cohort_month,
        CAST(date_trunc('month', i.invoice_ts) AS DATE)             AS activity_month
    FROM fact_invoice i
    JOIN dim_customer c USING (customer_id)
),
indexed AS (
    SELECT
        cohort_month,
        date_diff('month', cohort_month, activity_month)            AS months_since_acquisition,
        COUNT(DISTINCT customer_id)                                 AS active_customers
    FROM activity
    GROUP BY 1, 2
)
SELECT
    cohort_month,
    months_since_acquisition,
    active_customers,
    FIRST_VALUE(active_customers) OVER (
        PARTITION BY cohort_month ORDER BY months_since_acquisition
    )                                                               AS cohort_size,
    active_customers * 1.0 / FIRST_VALUE(active_customers) OVER (
        PARTITION BY cohort_month ORDER BY months_since_acquisition
    )                                                               AS retention_rate
FROM indexed
ORDER BY cohort_month, months_since_acquisition;
