-- =====================================================================
-- 01_staging.sql
-- Clean + classify every raw invoice line. Nothing is deleted silently:
-- each row gets a `row_status` so data-quality reporting can account
-- for 100% of the raw input (see 10_data_quality.sql).
--
-- Input : raw_transactions   (loaded by the Python runner from Parquet)
-- Output: stg_transactions   (one row per distinct raw line, typed + flagged)
--
-- Stages: typed -> deduped -> classified -> base_status -> reversal matching
-- A cancellation that exactly reverses an earlier sale (same customer,
-- product, price and quantity) voids BOTH lines - e.g. customer 16446's
-- 80,995-unit / £168k order that was cancelled minutes later. Leaving it in
-- would inflate gross sales, product rankings and basket pairs. Partial
-- returns that don't match a sale stay as 'return' (refunds).
-- =====================================================================

CREATE OR REPLACE TABLE stg_transactions AS
WITH typed AS (
    SELECT
        TRIM(invoice)                                   AS invoice_no,
        UPPER(TRIM(stock_code))                         AS stock_code,
        NULLIF(TRIM(description), '')                   AS description,
        CAST(quantity AS INTEGER)                       AS quantity,
        CAST(invoice_date AS TIMESTAMP)                 AS invoice_ts,
        CAST(price AS DECIMAL(12, 2))                   AS unit_price,
        NULLIF(TRIM(customer_id), '')                   AS customer_id,
        TRIM(country)                                   AS country
    FROM raw_transactions
),
-- The two workbook sheets overlap (1-9 Dec 2010) and the source also has
-- genuinely duplicated lines. An exact duplicate across every column is
-- treated as a double-load, so we keep one copy and count the rest.
deduped AS (
    SELECT
        *,
        COUNT(*) OVER (
            PARTITION BY invoice_no, stock_code, description, quantity,
                         invoice_ts, unit_price, customer_id, country
        ) AS copies,
        ROW_NUMBER() OVER (
            PARTITION BY invoice_no, stock_code, description, quantity,
                         invoice_ts, unit_price, customer_id, country
            ORDER BY invoice_ts
        ) AS copy_rank,
        ROW_NUMBER() OVER () AS line_id
    FROM typed
),
classified AS (
    SELECT
        *,
        -- Real merchandise vs. postage / fees / manual adjustments / vouchers.
        regexp_matches(stock_code, '^([0-9]{5}[A-Z]{0,2}|DCGS[0-9A-Z]+|SP[0-9]{4})$') AS is_product,
        invoice_no LIKE 'C%'                                                        AS is_cancellation,
        invoice_no LIKE 'A%'                                                        AS is_bad_debt_adjustment
    FROM deduped
    WHERE copy_rank = 1
),
base_status AS (
    SELECT
        *,
        CAST(quantity * unit_price AS DECIMAL(14, 2))    AS line_amount,
        CASE
            WHEN is_bad_debt_adjustment                          THEN 'excluded_bad_debt_adjustment'
            WHEN invoice_ts IS NULL OR quantity IS NULL          THEN 'excluded_unparseable'
            WHEN unit_price <= 0                                 THEN 'excluded_zero_or_negative_price'
            WHEN NOT is_product                                  THEN 'excluded_non_product_code'
            WHEN is_cancellation                                 THEN 'return'
            WHEN quantity <= 0                                   THEN 'excluded_stock_adjustment'
            ELSE 'sale'
        END                                              AS base_status
    FROM classified
),
-- Pair the n-th matching sale with the n-th matching cancellation (1:1).
sale_keys AS (
    SELECT line_id, invoice_ts, customer_id, stock_code, unit_price, quantity AS qty,
           ROW_NUMBER() OVER (PARTITION BY customer_id, stock_code, unit_price, quantity ORDER BY invoice_ts, line_id) AS k
    FROM base_status
    WHERE base_status = 'sale' AND customer_id IS NOT NULL
),
return_keys AS (
    SELECT line_id, invoice_ts, customer_id, stock_code, unit_price, -quantity AS qty,
           ROW_NUMBER() OVER (PARTITION BY customer_id, stock_code, unit_price, -quantity ORDER BY invoice_ts, line_id) AS k
    FROM base_status
    WHERE base_status = 'return' AND customer_id IS NOT NULL
),
reversals AS (
    SELECT s.line_id AS sale_line_id, r.line_id AS return_line_id
    FROM sale_keys s
    JOIN return_keys r
      ON  r.customer_id = s.customer_id
      AND r.stock_code  = s.stock_code
      AND r.unit_price  = s.unit_price
      AND r.qty         = s.qty
      AND r.k           = s.k
      AND r.invoice_ts >= s.invoice_ts
),
reversed_ids AS (
    SELECT sale_line_id AS line_id FROM reversals
    UNION ALL
    SELECT return_line_id FROM reversals
)
SELECT
    invoice_no,
    stock_code,
    description,
    quantity,
    invoice_ts,
    unit_price,
    customer_id,
    country,
    is_product,
    is_cancellation,
    copies - 1                                       AS duplicate_copies_dropped,
    line_amount,
    CASE
        WHEN rv.line_id IS NOT NULL AND is_cancellation THEN 'excluded_cancellation_of_voided_sale'
        WHEN rv.line_id IS NOT NULL                     THEN 'excluded_voided_sale'
        ELSE base_status
    END                                              AS row_status
FROM base_status b
LEFT JOIN reversed_ids rv USING (line_id);
