-- =====================================================================
-- 03_kpis.sql  -  business KPIs with window functions
--   kpi_monthly        : revenue trend, MoM / YoY growth, rolling avg
--   kpi_country        : country league table
--   kpi_product_pareto : ABC (Pareto) classification of products
-- =====================================================================

CREATE OR REPLACE TABLE kpi_monthly AS
WITH monthly_sales AS (
    SELECT
        CAST(date_trunc('month', invoice_ts) AS DATE)        AS month,
        SUM(basket_value)                                    AS gross_revenue,
        COUNT(*)                                             AS n_orders,
        COUNT(DISTINCT customer_id)                          AS active_customers,
        AVG(basket_value)                                    AS avg_order_value,
        AVG(n_distinct_products)                             AS avg_items_per_basket
    FROM fact_invoice
    GROUP BY 1
),
monthly_returns AS (
    SELECT CAST(date_trunc('month', invoice_ts) AS DATE) AS month, SUM(refund_amount) AS refunds
    FROM fact_returns
    GROUP BY 1
),
joined AS (
    SELECT s.*, COALESCE(r.refunds, 0) AS refunds, s.gross_revenue - COALESCE(r.refunds, 0) AS net_revenue
    FROM monthly_sales s
    LEFT JOIN monthly_returns r USING (month)
)
SELECT
    month,
    gross_revenue,
    refunds,
    net_revenue,
    n_orders,
    active_customers,
    avg_order_value,
    avg_items_per_basket,
    net_revenue / NULLIF(LAG(net_revenue, 1)  OVER w, 0) - 1                    AS mom_growth,
    net_revenue / NULLIF(LAG(net_revenue, 12) OVER w, 0) - 1                    AS yoy_growth,
    AVG(net_revenue) OVER (w ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)          AS rolling_3m_net_revenue,
    SUM(net_revenue) OVER (PARTITION BY EXTRACT(year FROM month) ORDER BY month) AS ytd_net_revenue,
    -- The last month in the data is partial (data stops 9 Dec 2011).
    month = MAX(month) OVER ()                                                  AS is_partial_month
FROM joined
WINDOW w AS (ORDER BY month)
ORDER BY month;

CREATE OR REPLACE TABLE kpi_country AS
WITH by_country AS (
    SELECT
        country,
        SUM(basket_value)                 AS revenue,
        COUNT(*)                          AS n_orders,
        COUNT(DISTINCT customer_id)       AS n_customers,
        AVG(basket_value)                 AS avg_order_value
    FROM fact_invoice
    GROUP BY country
)
SELECT
    DENSE_RANK() OVER (ORDER BY revenue DESC)                     AS revenue_rank,
    country,
    revenue,
    revenue / SUM(revenue) OVER ()                                AS revenue_share,
    n_orders,
    n_customers,
    avg_order_value,
    DENSE_RANK() OVER (ORDER BY avg_order_value DESC)             AS aov_rank
FROM by_country
ORDER BY revenue_rank;

CREATE OR REPLACE TABLE kpi_product_pareto AS
WITH product_revenue AS (
    SELECT stock_code, SUM(revenue) AS revenue, SUM(quantity) AS units, COUNT(DISTINCT invoice_no) AS n_baskets
    FROM fact_sales
    GROUP BY stock_code
),
cumulative AS (
    SELECT
        *,
        ROW_NUMBER() OVER (ORDER BY revenue DESC, stock_code)                                   AS revenue_rank,
        SUM(revenue) OVER (ORDER BY revenue DESC, stock_code ROWS UNBOUNDED PRECEDING)
            / SUM(revenue) OVER ()                                                              AS cumulative_share,
        COUNT(*) OVER ()                                                                        AS n_products
    FROM product_revenue
)
SELECT
    c.revenue_rank,
    c.stock_code,
    p.description,
    p.product_family,
    c.revenue,
    c.units,
    c.n_baskets,
    c.cumulative_share,
    c.revenue_rank * 1.0 / c.n_products                     AS product_percentile,
    CASE WHEN c.cumulative_share <= 0.80 THEN 'A'
         WHEN c.cumulative_share <= 0.95 THEN 'B'
         ELSE 'C' END                                       AS abc_class
FROM cumulative c
JOIN dim_product p USING (stock_code)
ORDER BY c.revenue_rank;
