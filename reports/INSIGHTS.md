# E-Commerce Basket Analytics — Insights Report

_Auto-generated from `data/warehouse.duckdb` on 21 Nov 2026. Data: UCI Online Retail II, 01 Dec 2009 – 09 Dec 2011._

## Executive summary

1. **Revenue is highly concentrated in a small loyal core.** Champions are 26% of customers but generate **71% of net revenue**; together with Loyal Customers that is 47% of customers → 86% of revenue.
2. **£1,643,888 of historic value is slipping away.** 895 At Risk / Can't Lose Them customers used to order often (avg net spend £1,683–£2,868) but have been silent for roughly a year.
3. **Baskets are wide, so cross-sell has room.** The average checkout has 25.1 distinct products and 92% contain 2+ items. 2,231 product pairs pass the support filter; **271 rules are high-converting** (confidence ≥ 50% and lift ≥ 5).
4. **The highest-lift pairs are mostly variants, not complements.** 96% of the top-50 pairs by lift (and 31% of all frequent pairs) are colour/design variants of one product (e.g. Poppy's Playhouse rooms, jumbo bag prints). Those are better sold as **bundles/sets**. True complements (bucket → spade, paper plates → napkins) drive **cross-sell**: 25 high-converting rules are complements.
5. **Rules predict future purchases, not just same-basket ones.** For the top rules, customers who bought A (without B) came back for B within 90 days at a median **1.9x** the base rate.
6. **Targeted cross-sell list is ready.** 4,278 customers in 7 actionable segments receive 12,602 ranked recommendations, worth an expected **£73,436** at historical conversion rates (conservative: one order line per recommendation).
7. **Retention is the growth lever.** 28% of customers ordered only once and on average only 21% of a cohort re-orders the following month.

## 1. Data & warehouse

- 1,067,371 raw invoice lines → 997,350 clean sales lines, 39,336 baskets, 5,839 registered customers, 4,731 products.
- 5,990 sale lines (£546,476) were fully reversed by a matching cancellation and voided on both sides — including a single £168k, 80,995-unit order cancelled minutes later.
- Gross sales £19,097,385; remaining partial refunds £169,950. AOV £485. UK = 85% of revenue.
- 7% of baskets are guest checkouts: kept for basket analysis, excluded from RFM.
- Every raw row is accounted for (reconciliation is a hard data-quality check):

| Row status                           |   Rows |
|:-------------------------------------|-------:|
| sale                                 | 997350 |
| excluded_exact_duplicate             |  34335 |
| return                               |  11924 |
| excluded_zero_or_negative_price      |   6032 |
| excluded_cancellation_of_voided_sale |   5990 |
| excluded_voided_sale                 |   5990 |
| excluded_non_product_code            |   5744 |
| excluded_bad_debt_adjustment         |      6 |

## 2. RFM segmentation

Scores 1–5 use `PERCENT_RANK()` so tied customers always share a score (27% of customers have exactly one order — `NTILE` would split them arbitrarily). Segments are assigned from the R × FM grid.

| Segment             |   Customers | % customers   | % revenue   |   Avg recency (d) |   Avg orders | Avg net spend   | Action                                                               |
|:--------------------|------------:|:--------------|:------------|------------------:|-------------:|:----------------|:---------------------------------------------------------------------|
| Champions           |        1507 | 25.8%         | 71.1%       |                20 |         15.1 | £7,719          | Reward & upsell: early access, premium bundles, referral asks        |
| Loyal Customers     |        1257 | 21.6%         | 15.0%       |                79 |          5.3 | £1,946          | Cross-sell complementary lines; loyalty tier                         |
| Potential Loyalists |         167 | 2.9%          | 0.4%        |                25 |          2.1 | £346            | Bundle offers built from high-lift pairs to grow basket size         |
| New Customers       |         229 | 3.9%          | 0.4%        |                30 |          1   | £295            | Onboarding series featuring the top "bought-together" pairs          |
| Need Attention      |         337 | 5.8%          | 0.6%        |               108 |          1.4 | £315            | Time-limited cross-sell offer on what they already buy               |
| At Risk             |         779 | 13.4%         | 8.0%        |               353 |          4.4 | £1,683          | Win-back with personalised complements + incentive                   |
| Can't Lose Them     |         116 | 2.0%          | 2.0%        |               492 |          6.3 | £2,868          | High-touch win-back: account manager call, best-seller restock alert |
| About to Sleep      |         584 | 10.0%         | 1.1%        |               315 |          1.3 | £299            | Low-cost reactivation email; popular bundles                         |
| Hibernating         |         415 | 7.1%          | 1.0%        |               541 |          1.4 | £403            | Include only in broad seasonal campaigns                             |
| Lost                |         441 | 7.6%          | 0.4%        |               571 |          1   | £150            | Suppress from paid channels                                          |

**How segments shop (basket behaviour):**

- **Champions:** avg basket £516, 21.6 distinct items, 93% multi-item baskets.
- **Loyal Customers:** avg basket £373, 20.6 distinct items, 93% multi-item baskets.
- **At Risk:** avg basket £384, 19.7 distinct items, 93% multi-item baskets.
- **New Customers:** avg basket £296, 23.6 distinct items, 97% multi-item baskets.
- **Lost:** avg basket £153, 14.4 distinct items, 92% multi-item baskets.

**Product-family affinity** (index 100 = same mix as the whole base):

| Segment             | Over-indexed family     |   Affinity index |
|:--------------------|:------------------------|-----------------:|
| New Customers       | Seasonal & Christmas    |              252 |
| Need Attention      | Jewellery & Accessories |              212 |
| Lost                | Jewellery & Accessories |              199 |
| Potential Loyalists | Seasonal & Christmas    |              196 |
| About to Sleep      | Jewellery & Accessories |              152 |
| Hibernating         | Lighting & Candles      |              139 |
| At Risk             | Jewellery & Accessories |              124 |
| Loyal Customers     | Storage                 |              121 |
| Can't Lose Them     | Other Gifts             |              116 |
| Champions           | Bags                    |              106 |

## 3. Market basket analysis

39,090 baskets, apriori-pruned to 621 frequent items (≥1% of baskets), self-joined into 2,231 pairs (≥0.5% support, lift > 1) → 4,462 directional rules.

**Top complementary pairs by lift** (variants excluded):

| Product A                        | Product B                          |   Baskets | Support   | Conf A→B   | Conf B→A   |   Lift |
|:---------------------------------|:-----------------------------------|----------:|:----------|:-----------|:-----------|-------:|
| DOORMAT 3 SMILEY CATS            | DOORMAT HEARTS                     |       220 | 0.56%     | 33%        | 17%        |    9.9 |
| DOORMAT SPOTTY HOME SWEET HOME   | DOORMAT NEW ENGLAND                |       342 | 0.87%     | 31%        | 28%        |    9.8 |
| DOORMAT WELCOME PUPPIES          | DOORMAT HEARTS                     |       207 | 0.53%     | 32%        | 16%        |    9.8 |
| JUMBO STORAGE BAG SKULLS         | JUMBO BAG SPACEBOY DESIGN          |       367 | 0.94%     | 30%        | 31%        |    9.7 |
| SET OF 36 PAISLEY FLOWER DOILIES | PACK OF 60 PINK PAISLEY CAKE CASES |       332 | 0.85%     | 46%        | 18%        |    9.7 |
| SET OF 36 TEATIME PAPER DOILIES  | 60 TEATIME FAIRY CAKE CASES        |       376 | 0.96%     | 49%        | 19%        |    9.6 |
| JUMBO BAG APPLES                 | LUNCH BAG VINTAGE DOILY            |       232 | 0.59%     | 26%        | 22%        |    9.6 |
| JUMBO BAG VINTAGE LEAF           | LUNCH BAG APPLE DESIGN             |       196 | 0.50%     | 24%        | 20%        |    9.6 |
| 6 RIBBONS RUSTIC CHARM           | SCANDINAVIAN REDS RIBBONS          |       303 | 0.78%     | 19%        | 39%        |    9.5 |
| JAM MAKING SET WITH JARS         | SET OF 4 PANTRY JELLY MOULDS       |       249 | 0.64%     | 24%        | 25%        |    9.4 |

**Most frequent pairs** (volume drivers):

| Product A                         | Product B                          |   Baskets | Best conf   |   Lift | Type       |
|:----------------------------------|:-----------------------------------|----------:|:------------|-------:|:-----------|
| JUMBO BAG PINK POLKADOT           | JUMBO BAG RED RETROSPOT            |      1358 | 63%         |    6.4 | variant    |
| JUMBO STORAGE BAG SUKI            | JUMBO BAG RED RETROSPOT            |      1227 | 56%         |    5.7 | complement |
| RED HANGING HEART T-LIGHT HOLDER  | WHITE HANGING HEART T-LIGHT HOLDER |      1193 | 70%         |    5.2 | variant    |
| LUNCH BAG RED RETROSPOT           | LUNCH BAG  BLACK SKULL.            |      1124 | 50%         |    6.8 | variant    |
| LUNCH BAG RED RETROSPOT           | LUNCH BAG SUKI  DESIGN             |      1121 | 49%         |    6.5 | variant    |
| LUNCH BAG RED RETROSPOT           | LUNCH BAG PINK POLKADOT            |      1105 | 54%         |    7.3 | variant    |
| JUMBO BAG RED RETROSPOT           | JUMBO BAG STRAWBERRY               |      1103 | 63%         |    6.5 | variant    |
| PACK OF 72 RETROSPOT CAKE CASES   | 60 TEATIME FAIRY CAKE CASES        |      1084 | 54%         |    7.3 | variant    |
| JUMBO SHOPPER VINTAGE RED PAISLEY | JUMBO BAG RED RETROSPOT            |      1077 | 52%         |    5.3 | complement |
| WOODEN PICTURE FRAME WHITE FINISH | WOODEN FRAME ANTIQUE WHITE         |      1074 | 56%         |   11.2 | variant    |

**High-converting complementary rules** (P(B | A) ≥ 50%, lift ≥ 5):

| If basket has…                    | …it also has                       | Confidence   |   Lift |   Baskets |
|:----------------------------------|:-----------------------------------|:-------------|-------:|----------:|
| PAINTED METAL PEARS ASSORTED      | ASSORTED COLOUR BIRD ORNAMENT      | 73%          |   10.3 |       522 |
| SET/6 RED SPOTTY PAPER PLATES     | SET/20 RED RETROSPOT PAPER NAPKINS | 69%          |   13.3 |       628 |
| SET/6 RED SPOTTY PAPER CUPS       | SET/20 RED RETROSPOT PAPER NAPKINS | 65%          |   12.6 |       515 |
| PINK DOUGHNUT TRINKET POT         | STRAWBERRY CERAMIC TRINKET BOX     | 58%          |   10.1 |       334 |
| PINK  POLKADOT PLATE              | BLUE POLKADOT CUP                  | 57%          |   30.9 |       272 |
| JUMBO STORAGE BAG SUKI            | JUMBO BAG RED RETROSPOT            | 56%          |    5.7 |      1227 |
| TOY TIDY PINK POLKADOT            | RECYCLING BAG RETROSPOT            | 56%          |   15.3 |       568 |
| VINTAGE HEADS AND TAILS CARD GAME | VINTAGE SNAP CARDS                 | 55%          |   12.6 |       638 |
| RED METAL BEACH SPADE             | BOYS VINTAGE TIN SEASIDE BUCKET    | 54%          |   49.7 |       220 |
| RED METAL BEACH SPADE             | GIRLS VINTAGE TIN SEASIDE BUCKET   | 54%          |   49.4 |       222 |

**Cross-visit conversion** — after buying A *without* B, share who bought B within 90 days:

| Bought first                       | Came back for                  |   Eligible |   Converted | 90-day conv.   | vs baseline   |
|:-----------------------------------|:-------------------------------|-----------:|------------:|:---------------|:--------------|
| JUMBO BAG APPLES                   | JUMBO BAG PEARS                |        221 |          56 | 25.3%          | 5.7x          |
| POPPY'S PLAYHOUSE LIVINGROOM       | POPPY'S PLAYHOUSE BEDROOM      |         53 |          11 | 20.8%          | 3.2x          |
| PINK  POLKADOT PLATE               | PINK  POLKADOT CUP             |         53 |          11 | 20.8%          | 4.6x          |
| GREEN POLKADOT BOWL                | BLUE POLKADOT BOWL             |         51 |          10 | 19.6%          | 4.1x          |
| BLUE POLKADOT PLATE                | BLUE POLKADOT CUP              |         46 |           9 | 19.6%          | 4.0x          |
| RED RETROSPOT CUP                  | RED RETROSPOT PLATE            |        138 |          27 | 19.6%          | 4.0x          |
| SET/6 TURQUOISE BUTTERFLY T-LIGHTS | SET/6 PINK  BUTTERFLY T-LIGHTS |         43 |           8 | 18.6%          | 5.2x          |
| PINK  POLKADOT PLATE               | PINK POLKADOT BOWL             |         65 |          12 | 18.5%          | 4.0x          |

## 4. Strategic cross-sell targets

Each target customer gets up to 3 products they have **never bought**, chosen by the strongest rule whose antecedent they already own (score = confidence × ln(lift), variants down-weighted). Full list: `reports/tables/cross_sell_recommendations.csv`.

| Segment             |   Customers targeted | Avg confidence   | Complement recs   | Expected revenue   | Most recommended product           |
|:--------------------|---------------------:|:-----------------|:------------------|:-------------------|:-----------------------------------|
| Champions           |                 1497 | 56%              | 29%               | £26,026            | WOODEN STAR CHRISTMAS SCANDINAVIAN |
| Loyal Customers     |                 1232 | 53%              | 31%               | £21,531            | VINTAGE SNAP CARDS                 |
| Potential Loyalists |                  158 | 49%              | 30%               | £2,638             | JUMBO STORAGE BAG SUKI             |
| New Customers       |                  215 | 47%              | 28%               | £3,504             | WHITE HANGING HEART T-LIGHT HOLDER |
| Need Attention      |                  301 | 48%              | 29%               | £5,011             | WHITE HANGING HEART T-LIGHT HOLDER |
| At Risk             |                  761 | 50%              | 34%               | £12,776            | JUMBO STORAGE BAG SUKI             |
| Can't Lose Them     |                  114 | 50%              | 38%               | £1,951             | JUMBO BAG RED RETROSPOT            |

Example — top At Risk customer's win-back recommendations:

|   customer_id | segment   |   rec_rank | recommended_product         | because_they_bought            | confidence   |   lift |   expected_value |
|--------------:|:----------|-----------:|:----------------------------|:-------------------------------|:-------------|-------:|-----------------:|
|         16754 | At Risk   |          1 | FELTCRAFT DOLL ROSIE        | FELTCRAFT DOLL EMILY           | 56%          |  30.26 |             8.29 |
|         16754 | At Risk   |          2 | FELTCRAFT DOLL MOLLY        | FELTCRAFT DOLL EMILY           | 55%          |  28.8  |             6.49 |
|         16754 | At Risk   |          3 | PACK OF 72 SKULL CAKE CASES | PACK OF 20 SKULL PAPER NAPKINS | 37%          |  10.52 |             2.46 |

## 5. Recommendations

1. **Win-back first.** Launch a personalised win-back for At Risk + Can't Lose Them using their recommended complements plus an incentive; it targets the largest pool of lapsed value.
2. **Bundle the variants.** Sell high-lift variant pairs (polkadot/retrospot tableware, Poppy's Playhouse rooms, jumbo bag designs) as pre-built sets at a small bundle discount to lift units per basket.
3. **Put complements on the product page and in the cart.** Use the high-converting rules as 'frequently bought together' widgets — they already convert ≥50% in-basket.
4. **Trigger post-purchase emails** for the sequential rules with the best 90-day conversion; the median lag tells you when to send.
5. **Convert one-timers.** New Customers and Potential Loyalists get an onboarding series featuring the most frequent pairs from their first basket's product family.
6. **Measure it.** Hold out 10% of each targeted segment as control to measure true incremental revenue.

## Charts

![01_monthly_revenue](figures/01_monthly_revenue.png)
![02_rfm_segments](figures/02_rfm_segments.png)
![03_rf_heatmap](figures/03_rf_heatmap.png)
![04_top_complement_pairs](figures/04_top_complement_pairs.png)
![05_rules_scatter](figures/05_rules_scatter.png)
![06_cohort_retention](figures/06_cohort_retention.png)
![07_cross_sell_by_segment](figures/07_cross_sell_by_segment.png)
![08_product_pareto](figures/08_product_pareto.png)
