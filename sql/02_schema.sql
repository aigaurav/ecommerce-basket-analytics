-- =====================================================================
-- 02_schema.sql
-- Star schema built from stg_transactions.
--
--   dim_product   (stock_code PK)        dim_customer (customer_id PK)
--   dim_date      (date_key PK)
--   fact_sales    (invoice line grain, sales only)
--   fact_returns  (invoice line grain, cancellations only)
--   fact_invoice  (invoice/basket grain - one row per checkout)
--
-- Guest checkouts (no customer_id) are KEPT in fact_sales/fact_invoice:
-- they are valid baskets for market basket analysis, but they are
-- excluded from customer-level work (RFM, cohorts, targeting).
-- =====================================================================

-- ---------------------------------------------------------------------
-- product_type(): the head noun of a description, singularised.
--   'PINK  POLKADOT CUP' -> 'CUP',  'SET OF 3 CAKE TINS' -> 'TIN'
-- Two products of the same type in different colours/designs are
-- substitutes or collection pieces, not complements (see 05_*.sql).
-- ---------------------------------------------------------------------
CREATE OR REPLACE MACRO product_type(descr) AS
    regexp_replace(
        list_last(string_split(regexp_replace(TRIM(UPPER(descr)), '[^A-Z ]+|\s+', ' ', 'g').trim(), ' ')),
        '(ES|S)$', '');

-- product_line(): leading words that name the range.
--   'JUMBO BAG RED RETROSPOT' -> 'JUMBO BAG',  'SET OF 3 CAKE TINS' -> 'SET OF 3 CAKE'
CREATE OR REPLACE MACRO product_line(descr) AS (
    WITH t AS (SELECT string_split(regexp_replace(TRIM(UPPER(descr)), '[^A-Z0-9 ]+|\s+', ' ', 'g').trim(), ' ') AS w)
    SELECT array_to_string(w[1:CASE WHEN w[2] = 'OF' THEN 4 ELSE 2 END], ' ') FROM t
);

-- ---------------------------------------------------------------------
-- dim_product: one canonical description per stock code (the most
-- frequently used one - the raw data has typos and re-labelled items).
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE dim_product AS
WITH desc_counts AS (
    SELECT stock_code, description, COUNT(*) AS n_lines
    FROM stg_transactions
    WHERE row_status IN ('sale', 'return') AND description IS NOT NULL
    GROUP BY stock_code, description
),
canonical AS (
    SELECT
        stock_code,
        description,
        ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY n_lines DESC, description) AS rn
    FROM desc_counts
),
price_stats AS (
    SELECT
        stock_code,
        MEDIAN(unit_price)              AS median_unit_price,
        MIN(invoice_ts)                 AS first_sold_ts,
        MAX(invoice_ts)                 AS last_sold_ts,
        COUNT(DISTINCT invoice_no)      AS n_invoices
    FROM stg_transactions
    WHERE row_status = 'sale'
    GROUP BY stock_code
)
SELECT
    p.stock_code,
    COALESCE(c.description, 'UNKNOWN ' || p.stock_code)            AS description,
    product_type(c.description)                                     AS product_type,
    product_line(c.description)                                     AS product_line,
    -- Keyword taxonomy: the source has no category column, so derive a
    -- coarse product family from the description for roll-ups.
    CASE
        WHEN c.description ILIKE '%CHRISTMAS%' OR c.description ILIKE '%XMAS%'
          OR c.description ILIKE '%ADVENT%'   OR c.description ILIKE '%BAUBLE%'   THEN 'Seasonal & Christmas'
        WHEN c.description ILIKE '%BAG%'     OR c.description ILIKE '%PURSE%'
          OR c.description ILIKE '%TOTE%'                                         THEN 'Bags'
        WHEN c.description ILIKE '%CANDLE%' OR c.description ILIKE '%T-LIGHT%'
          OR c.description ILIKE '%TEALIGHT%' OR c.description ILIKE '%LANTERN%'
          OR c.description ILIKE '%LIGHT%'                                        THEN 'Lighting & Candles'
        WHEN c.description ILIKE '%MUG%'     OR c.description ILIKE '%CUP%'
          OR c.description ILIKE '%TEA%'     OR c.description ILIKE '%PLATE%'
          OR c.description ILIKE '%BOWL%'    OR c.description ILIKE '%JUG%'
          OR c.description ILIKE '%CAKE%'    OR c.description ILIKE '%BAKING%'
          OR c.description ILIKE '%LUNCH BOX%' OR c.description ILIKE '%BOTTLE%'
          OR c.description ILIKE '%NAPKIN%'  OR c.description ILIKE '%CUTLERY%'   THEN 'Kitchen & Dining'
        WHEN c.description ILIKE '%CARD%'    OR c.description ILIKE '%WRAP%'
          OR c.description ILIKE '%PAPER%'   OR c.description ILIKE '%NOTEBOOK%'
          OR c.description ILIKE '%PEN %'    OR c.description ILIKE '%PENCIL%'
          OR c.description ILIKE '%STICKER%' OR c.description ILIKE '%RIBBON%'    THEN 'Stationery & Gift Wrap'
        WHEN c.description ILIKE '%FRAME%'   OR c.description ILIKE '%SIGN%'
          OR c.description ILIKE '%CLOCK%'   OR c.description ILIKE '%CUSHION%'
          OR c.description ILIKE '%DOORMAT%' OR c.description ILIKE '%MIRROR%'
          OR c.description ILIKE '%HOOK%'    OR c.description ILIKE '%HANGING%'
          OR c.description ILIKE '%DECORATION%' OR c.description ILIKE '%VASE%'   THEN 'Home Decor'
        WHEN c.description ILIKE '%TOY%'     OR c.description ILIKE '%GAME%'
          OR c.description ILIKE '%DOLL%'    OR c.description ILIKE '%CHILDREN%'
          OR c.description ILIKE '%KIDS%'    OR c.description ILIKE '%SPACEBOY%'
          OR c.description ILIKE '%DOLLY GIRL%'                                   THEN 'Kids & Toys'
        WHEN c.description ILIKE '%GARDEN%'  OR c.description ILIKE '%PLANT%'
          OR c.description ILIKE '%BIRD%'                                         THEN 'Garden'
        WHEN c.description ILIKE '%NECKLACE%' OR c.description ILIKE '%EARRING%'
          OR c.description ILIKE '%BRACELET%' OR c.description ILIKE '%RING%'
          OR c.description ILIKE '%HAIR%'                                         THEN 'Jewellery & Accessories'
        WHEN c.description ILIKE '%BOX%'     OR c.description ILIKE '%TIN%'
          OR c.description ILIKE '%JAR%'     OR c.description ILIKE '%STORAGE%'
          OR c.description ILIKE '%BASKET%'                                       THEN 'Storage'
        ELSE 'Other Gifts'
    END                                                             AS product_family,
    s.median_unit_price,
    CASE
        WHEN s.median_unit_price IS NULL THEN 'unknown'
        WHEN s.median_unit_price < 1     THEN 'under £1'
        WHEN s.median_unit_price < 3     THEN '£1-3'
        WHEN s.median_unit_price < 10    THEN '£3-10'
        ELSE '£10+'
    END                                                             AS price_band,
    s.first_sold_ts,
    s.last_sold_ts,
    COALESCE(s.n_invoices, 0)                                       AS n_invoices
FROM (SELECT DISTINCT stock_code FROM stg_transactions WHERE row_status IN ('sale', 'return')) p
LEFT JOIN canonical c   ON c.stock_code = p.stock_code AND c.rn = 1
LEFT JOIN price_stats s ON s.stock_code = p.stock_code;

-- ---------------------------------------------------------------------
-- fact_sales / fact_returns: invoice-line grain
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE fact_sales AS
SELECT
    invoice_no,
    CAST(invoice_ts AS DATE)            AS date_key,
    invoice_ts,
    customer_id,
    country,
    stock_code,
    quantity,
    unit_price,
    line_amount                         AS revenue
FROM stg_transactions
WHERE row_status = 'sale';

CREATE OR REPLACE TABLE fact_returns AS
SELECT
    invoice_no,
    CAST(invoice_ts AS DATE)            AS date_key,
    invoice_ts,
    customer_id,
    country,
    stock_code,
    -quantity                           AS quantity_returned,
    unit_price,
    -line_amount                        AS refund_amount
FROM stg_transactions
WHERE row_status = 'return';

-- ---------------------------------------------------------------------
-- fact_invoice: one row per basket (checkout)
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE fact_invoice AS
SELECT
    invoice_no,
    MIN(invoice_ts)                     AS invoice_ts,
    CAST(MIN(invoice_ts) AS DATE)       AS date_key,
    ANY_VALUE(customer_id)              AS customer_id,
    ANY_VALUE(country)                  AS country,
    COUNT(*)                            AS n_lines,
    COUNT(DISTINCT stock_code)          AS n_distinct_products,
    SUM(quantity)                       AS units,
    SUM(revenue)                        AS basket_value
FROM fact_sales
GROUP BY invoice_no;

-- ---------------------------------------------------------------------
-- dim_customer: registered customers with lifetime facts
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE dim_customer AS
WITH country_mode AS (
    SELECT customer_id, country,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY COUNT(*) DESC, country) AS rn
    FROM fact_invoice
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id, country
),
sales AS (
    SELECT customer_id,
           MIN(invoice_ts)              AS first_purchase_ts,
           MAX(invoice_ts)              AS last_purchase_ts,
           COUNT(*)                     AS n_invoices,
           SUM(basket_value)            AS gross_revenue
    FROM fact_invoice
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
),
refunds AS (
    SELECT customer_id, SUM(refund_amount) AS refunds
    FROM fact_returns
    WHERE customer_id IS NOT NULL
    GROUP BY customer_id
)
SELECT
    s.customer_id,
    cm.country,
    s.first_purchase_ts,
    s.last_purchase_ts,
    CAST(date_trunc('month', s.first_purchase_ts) AS DATE)  AS acquisition_month,
    s.n_invoices,
    s.gross_revenue,
    COALESCE(r.refunds, 0)                                  AS refunds,
    s.gross_revenue - COALESCE(r.refunds, 0)                AS net_revenue
FROM sales s
JOIN country_mode cm  ON cm.customer_id = s.customer_id AND cm.rn = 1
LEFT JOIN refunds r   ON r.customer_id = s.customer_id;

-- ---------------------------------------------------------------------
-- dim_date: contiguous calendar covering the data
-- ---------------------------------------------------------------------
CREATE OR REPLACE TABLE dim_date AS
SELECT
    CAST(d AS DATE)                                   AS date_key,
    EXTRACT(year FROM d)                              AS year,
    EXTRACT(quarter FROM d)                           AS quarter,
    EXTRACT(month FROM d)                             AS month,
    CAST(date_trunc('month', d) AS DATE)              AS month_start,
    strftime(d, '%a')                                 AS weekday_name,
    EXTRACT(isodow FROM d)                            AS iso_weekday,
    EXTRACT(isodow FROM d) IN (6, 7)                  AS is_weekend
FROM generate_series(
        (SELECT CAST(MIN(invoice_ts) AS DATE) FROM stg_transactions),
        (SELECT CAST(MAX(invoice_ts) AS DATE) FROM stg_transactions),
        INTERVAL 1 DAY
     ) AS t(d);
