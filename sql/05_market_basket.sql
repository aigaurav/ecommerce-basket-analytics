-- =====================================================================
-- 05_market_basket.sql  -  Market Basket Analysis in pure SQL
--
-- Basket   = one invoice (checkout). Guest checkouts are included.
-- Item set = DISTINCT products in the basket (quantity doesn't matter).
--
-- Metrics for a pair {A, B} over N baskets:
--   support(A,B)      = n_AB / N                     how common the pair is
--   confidence(A->B)  = n_AB / n_A                   "conversion": P(B | A in basket)
--   lift(A,B)         = n_AB * N / (n_A * n_B)       >1 = bought together more than chance
--   leverage(A,B)     = s_AB - s_A * s_B             absolute co-occurrence above chance
--   conviction(A->B)  = (1 - s_B) / (1 - conf(A->B)) how much A->B fails less than chance
--
-- Apriori pruning: a pair can't be frequent unless both items are, so we
-- self-join only frequent items. This cuts the pair space ~10x.
--
-- Outputs: mba_baskets, mba_item_support, mba_pairs, mba_rules
-- =====================================================================

-- Distinct product lines per basket (bulk outlier invoices removed)
CREATE OR REPLACE TABLE mba_baskets AS
WITH params AS (SELECT * FROM analysis_params),
basket_items AS (
    SELECT DISTINCT invoice_no, stock_code
    FROM fact_sales
),
basket_sizes AS (
    SELECT invoice_no, COUNT(*) AS n_items
    FROM basket_items
    GROUP BY invoice_no
)
SELECT bi.invoice_no, bi.stock_code, bs.n_items
FROM basket_items bi
JOIN basket_sizes bs USING (invoice_no)
CROSS JOIN params
WHERE bs.n_items <= params.max_basket_items;

-- Single-item support (+ apriori frequent-item flag)
CREATE OR REPLACE TABLE mba_item_support AS
WITH params AS (SELECT * FROM analysis_params),
n AS (SELECT COUNT(DISTINCT invoice_no) AS n_baskets FROM mba_baskets),
item_counts AS (
    SELECT stock_code, COUNT(*) AS n_baskets_with_item
    FROM mba_baskets
    GROUP BY stock_code
)
SELECT
    ic.stock_code,
    ic.n_baskets_with_item,
    n.n_baskets,
    ic.n_baskets_with_item * 1.0 / n.n_baskets                         AS support,
    ic.n_baskets_with_item * 1.0 / n.n_baskets >= params.min_item_support AS is_frequent,
    DENSE_RANK() OVER (ORDER BY ic.n_baskets_with_item DESC)          AS popularity_rank
FROM item_counts ic
CROSS JOIN n
CROSS JOIN params;

-- Frequent pairs with all association metrics
CREATE OR REPLACE TABLE mba_pairs AS
WITH params AS (SELECT * FROM analysis_params),
frequent_items AS (
    SELECT stock_code, n_baskets_with_item, n_baskets
    FROM mba_item_support
    WHERE is_frequent
),
frequent_lines AS (               -- basket lines restricted to frequent items
    SELECT b.invoice_no, b.stock_code, SUM(s.revenue) AS line_revenue
    FROM mba_baskets b
    JOIN frequent_items f USING (stock_code)
    JOIN fact_sales s ON s.invoice_no = b.invoice_no AND s.stock_code = b.stock_code
    GROUP BY b.invoice_no, b.stock_code
),
pair_counts AS (                  -- the self-join: every unordered pair per basket
    SELECT
        a.stock_code                          AS item_a,
        b.stock_code                          AS item_b,
        COUNT(*)                              AS n_ab,
        SUM(a.line_revenue + b.line_revenue)  AS pair_line_revenue
    FROM frequent_lines a
    JOIN frequent_lines b
      ON a.invoice_no = b.invoice_no
     AND a.stock_code < b.stock_code
    GROUP BY a.stock_code, b.stock_code
),
product_tokens AS (              -- ordered word tokens + bigrams for variant detection
    SELECT *,
           list_distinct(tok)                                                     AS words,
           list_transform(range(1, len(tok)), lambda i: tok[i] || ' ' || tok[i + 1]) AS bigrams
    FROM (SELECT *, string_split(regexp_replace(UPPER(description), '[^A-Z0-9 ]+|\s+', ' ', 'g').trim(), ' ') AS tok
          FROM dim_product)
),
metrics AS (
    SELECT
        pc.item_a,
        pc.item_b,
        pc.n_ab,
        pc.pair_line_revenue,
        fa.n_baskets_with_item                                              AS n_a,
        fb.n_baskets_with_item                                              AS n_b,
        fa.n_baskets                                                        AS n_baskets,
        pc.n_ab * 1.0 / fa.n_baskets                                        AS support_ab,
        fa.n_baskets_with_item * 1.0 / fa.n_baskets                         AS support_a,
        fb.n_baskets_with_item * 1.0 / fa.n_baskets                         AS support_b,
        pc.n_ab * 1.0 / fa.n_baskets_with_item                              AS confidence_a_to_b,
        pc.n_ab * 1.0 / fb.n_baskets_with_item                              AS confidence_b_to_a,
        pc.n_ab * 1.0 * fa.n_baskets / (fa.n_baskets_with_item * fb.n_baskets_with_item) AS lift,
        pc.n_ab * 1.0 / (fa.n_baskets_with_item + fb.n_baskets_with_item - pc.n_ab)      AS jaccard
    FROM pair_counts pc
    JOIN frequent_items fa ON fa.stock_code = pc.item_a
    JOIN frequent_items fb ON fb.stock_code = pc.item_b
)
SELECT
    m.item_a,
    pa.description                                          AS description_a,
    m.item_b,
    pb.description                                          AS description_b,
    pa.product_family                                       AS family_a,
    pb.product_family                                       AS family_b,
    m.n_ab, m.n_a, m.n_b, m.n_baskets,
    m.support_ab, m.support_a, m.support_b,
    m.confidence_a_to_b,
    m.confidence_b_to_a,
    m.lift,
    m.support_ab - m.support_a * m.support_b                AS leverage,
    m.jaccard,
    m.pair_line_revenue,
    -- Colour/design variants ("PINK POLKADOT CUP" + "BLUE POLKADOT CUP") show
    -- sky-high lift but are substitutes or collection sets, not complements.
    -- Flag them so cross-sell can favour true complements (bucket -> spade).
    (pa.product_type = pb.product_type
        OR pa.product_line = pb.product_line
        -- word-set Jaccard: 'HOT WATER BOTTLE KEEP CALM' vs 'LOVE HOT WATER BOTTLE' = 0.5
        OR len(list_intersect(pa.words, pb.words)) * 1.0
           / len(list_distinct(list_concat(pa.words, pb.words))) >= 0.5
        -- shared two-word phrase naming the product: 'CHARLOTTE BAG PINK POLKADOT'
        -- vs 'RED RETROSPOT CHARLOTTE BAG' share 'CHARLOTTE BAG' (BAG = product type).
        -- Design phrases like 'RED RETROSPOT' don't count, so cup + plate stay complements.
        OR len(list_filter(list_intersect(pa.bigrams, pb.bigrams),
                           lambda bg: regexp_replace(split_part(bg, ' ', 2), '(ES|S)$', '') IN (pa.product_type, pb.product_type))) > 0
        OR jaro_winkler_similarity(pa.description, pb.description) >= 0.90)  AS is_variant_pair,
    pa.product_family = pb.product_family                   AS same_family,
    DENSE_RANK() OVER (ORDER BY m.lift DESC)                AS lift_rank,
    DENSE_RANK() OVER (ORDER BY m.n_ab DESC)                AS frequency_rank
FROM metrics m
JOIN product_tokens pa ON pa.stock_code = m.item_a
JOIN product_tokens pb ON pb.stock_code = m.item_b
CROSS JOIN params
WHERE m.support_ab >= params.min_pair_support
  AND m.n_ab       >= params.min_pair_baskets
  AND m.lift       >  params.min_lift;

-- Directional rules A -> B (both directions of each pair)
CREATE OR REPLACE TABLE mba_rules AS
WITH directed AS (
    SELECT item_a AS antecedent, description_a AS antecedent_desc,
           item_b AS consequent, description_b AS consequent_desc,
           family_a AS antecedent_family, family_b AS consequent_family,
           n_ab, n_a AS n_antecedent, support_ab, support_b AS consequent_support,
           confidence_a_to_b AS confidence, lift, leverage, is_variant_pair, same_family
    FROM mba_pairs
    UNION ALL
    SELECT item_b, description_b, item_a, description_a, family_b, family_a,
           n_ab, n_b, support_ab, support_a,
           confidence_b_to_a, lift, leverage, is_variant_pair, same_family
    FROM mba_pairs
)
SELECT
    *,
    CASE WHEN confidence >= 1 THEN NULL
         ELSE (1 - consequent_support) / (1 - confidence) END              AS conviction,
    -- "High-converting": strong conditional probability AND real association.
    confidence >= 0.5 AND lift >= 5                                        AS is_high_converting,
    ROW_NUMBER() OVER (PARTITION BY antecedent ORDER BY confidence DESC, lift DESC) AS rank_for_antecedent
FROM directed;
