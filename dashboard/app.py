"""Interactive dashboard over the DuckDB warehouse.

    streamlit run dashboard/app.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from basket_analytics.config import DEFAULT_DB  # noqa: E402

SERIES_1, SERIES_2, DEEMPH = "#2a78d6", "#eb6834", "#c3c2b7"
BLUE_SCALE = ["#f0efec", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
LAYOUT = dict(margin=dict(l=10, r=10, t=70, b=10), font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif"),
              hoverlabel=dict(font_size=12), legend=dict(orientation="h", y=1.0, yanchor="bottom", x=0, title_text=""))

st.set_page_config(page_title="E-Commerce Basket Analytics", page_icon="🧺", layout="wide")


@st.cache_resource
def get_con() -> duckdb.DuckDBPyConnection:
    if not DEFAULT_DB.exists():
        st.error("Warehouse not found. Run `python main.py all` first.")
        st.stop()
    return duckdb.connect(str(DEFAULT_DB), read_only=True)


@st.cache_data
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    return get_con().execute(sql, list(params)).df()


def gbp(v: float) -> str:
    return f"£{v / 1e6:.2f}M" if abs(v) >= 1e6 else f"£{v:,.0f}"


st.title("🧺 E-Commerce Basket Analytics")
st.caption("UCI Online Retail II · Dec 2009 – Dec 2011 · SQL-first RFM segmentation, market basket analysis "
           "and cross-sell targeting on a DuckDB star schema")

tabs = st.tabs(["Overview", "RFM segments", "Market basket", "Cross-sell targets", "Cohorts", "SQL explorer"])

# --------------------------------------------------------------------- Overview
with tabs[0]:
    k = q("""SELECT (SELECT SUM(revenue) FROM fact_sales) - (SELECT SUM(refund_amount) FROM fact_returns) AS net,
                    (SELECT COUNT(*) FROM fact_invoice) AS orders,
                    (SELECT COUNT(*) FROM dim_customer) AS customers,
                    (SELECT AVG(basket_value) FROM fact_invoice) AS aov,
                    (SELECT AVG(n_distinct_products) FROM fact_invoice) AS items""").iloc[0]
    c = st.columns(5)
    c[0].metric("Net revenue", gbp(k.net))
    c[1].metric("Orders", f"{int(k.orders):,}")
    c[2].metric("Customers", f"{int(k.customers):,}")
    c[3].metric("Avg order value", gbp(k.aov))
    c[4].metric("Avg products / basket", f"{k['items']:.1f}")

    m = q("SELECT * FROM kpi_monthly WHERE NOT is_partial_month ORDER BY month")
    fig = go.Figure(go.Scatter(x=m.month, y=m.net_revenue, mode="lines+markers", line=dict(color=SERIES_1, width=2),
                               marker=dict(size=7), customdata=m[["n_orders", "mom_growth"]],
                               hovertemplate="%{x|%b %Y}<br>Net £%{y:,.0f}<br>%{customdata[0]:,} orders"
                                             "<br>MoM %{customdata[1]:+.1%}<extra></extra>"))
    fig.update_layout(title="Net revenue by month", hovermode="x unified", **LAYOUT)
    fig.update_yaxes(tickprefix="£", rangemode="tozero")
    st.plotly_chart(fig, use_container_width=True)

    left, right = st.columns(2)
    ctry = q("SELECT * FROM kpi_country ORDER BY revenue_rank LIMIT 10").iloc[::-1]
    f2 = px.bar(ctry, x="revenue", y="country", orientation="h", title="Top 10 countries by revenue",
                color_discrete_sequence=[SERIES_1], hover_data={"n_customers": True, "avg_order_value": ":.0f"})
    f2.update_layout(**LAYOUT)
    f2.update_xaxes(type="log", title="revenue (log scale, £)")
    left.plotly_chart(f2, use_container_width=True)
    par = q("SELECT abc_class, COUNT(*) AS products, SUM(revenue) AS revenue FROM kpi_product_pareto GROUP BY 1 ORDER BY 1")
    par["revenue_share"] = par.revenue / par.revenue.sum()
    right.markdown("**ABC product classes**")
    right.dataframe(par.style.format({"revenue": "£{:,.0f}", "revenue_share": "{:.1%}"}), hide_index=True,
                    use_container_width=True)
    right.caption("A = products making the first 80% of revenue, B = next 15%, C = long tail.")

# --------------------------------------------------------------------- RFM
with tabs[1]:
    seg = q("SELECT * FROM rfm_segment_summary ORDER BY segment_order")
    fig = go.Figure()
    fig.add_bar(y=seg.segment, x=seg.customer_share, name="Share of customers", orientation="h", marker_color=DEEMPH)
    fig.add_bar(y=seg.segment, x=seg.revenue_share, name="Share of net revenue", orientation="h", marker_color=SERIES_1)
    fig.update_layout(barmode="group", title="Customers vs revenue by segment", height=460, **LAYOUT)
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(tickformat=".0%")
    c1, c2 = st.columns([3, 2])
    c1.plotly_chart(fig, use_container_width=True)
    grid = q("SELECT * FROM rfm_grid")
    heat = grid.pivot(index="f_score", columns="r_score", values="n_customers").sort_index(ascending=False)
    fh = px.imshow(heat, text_auto=True, color_continuous_scale=BLUE_SCALE, aspect="auto",
                   labels=dict(x="Recency score", y="Frequency score", color="customers"), title="R x F grid")
    fh.update_layout(**LAYOUT)
    c2.plotly_chart(fh, use_container_width=True)

    st.subheader("Segment playbook")
    st.dataframe(
        seg[["segment", "n_customers", "customer_share", "revenue_share", "avg_recency_days", "avg_frequency",
             "avg_monetary", "recommended_action"]].style.format(
            {"customer_share": "{:.1%}", "revenue_share": "{:.1%}", "avg_recency_days": "{:.0f}",
             "avg_frequency": "{:.1f}", "avg_monetary": "£{:,.0f}"}),
        hide_index=True, use_container_width=True)

    st.subheader("Look up a customer")
    cid = st.text_input("Customer ID", value="12347")
    if cid:
        row = q("SELECT * FROM rfm_scores WHERE customer_id = ?", (cid.strip(),))
        if row.empty:
            st.info("Not found (guest, or net revenue ≤ 0).")
        else:
            r = row.iloc[0]
            cc = st.columns(5)
            cc[0].metric("Segment", r.segment)
            cc[1].metric("RFM cell", r.rfm_cell)
            cc[2].metric("Recency", f"{r.recency_days} days")
            cc[3].metric("Orders", int(r.frequency))
            cc[4].metric("Net spend", gbp(float(r.monetary)))

# --------------------------------------------------------------------- Market basket
with tabs[2]:
    f1, f2, f3, f4 = st.columns(4)
    min_lift = f1.slider("Min lift", 1.0, 50.0, 5.0, 0.5)
    min_conf = f2.slider("Min confidence", 0.0, 1.0, 0.3, 0.05)
    kind = f3.selectbox("Pair type", ["All", "Complements only", "Variants only"])
    search = f4.text_input("Product contains", "")
    where = ["lift >= ?", "confidence >= ?"]
    params: list = [min_lift, min_conf]
    if kind == "Complements only":
        where.append("NOT is_variant_pair")
    elif kind == "Variants only":
        where.append("is_variant_pair")
    if search:
        where.append("(antecedent_desc ILIKE ? OR consequent_desc ILIKE ?)")
        params += [f"%{search}%", f"%{search}%"]
    rules = q(f"SELECT * FROM mba_rules WHERE {' AND '.join(where)} ORDER BY lift DESC, confidence DESC",
              tuple(params))
    st.caption(f"{len(rules):,} rules match · same-basket confidence = P(consequent | antecedent in basket)")
    sc = px.scatter(rules, x="support_ab", y="confidence", size="lift", log_x=True, size_max=14, opacity=0.6,
                    color=rules.is_variant_pair.map({True: "Variant / same range", False: "Complement"}),
                    color_discrete_map={"Complement": SERIES_1, "Variant / same range": SERIES_2},
                    hover_data={"antecedent_desc": True, "consequent_desc": True, "lift": ":.1f",
                                "support_ab": ":.3%", "confidence": ":.0%"},
                    labels={"support_ab": "support", "color": ""}, title="Rules: support vs confidence (size = lift)")
    sc.update_layout(**LAYOUT)
    sc.update_yaxes(tickformat=".0%")
    st.plotly_chart(sc, use_container_width=True)
    st.dataframe(rules[["antecedent_desc", "consequent_desc", "n_ab", "support_ab", "confidence", "lift",
                        "conviction", "is_variant_pair", "is_high_converting"]].head(500).style.format(
        {"support_ab": "{:.2%}", "confidence": "{:.0%}", "lift": "{:.1f}", "conviction": "{:.2f}"}),
        hide_index=True, use_container_width=True, height=380)

    st.subheader("Do rules convert across visits?")
    seq = q("SELECT * FROM rule_sequential_conversion WHERE eligible_customers >= 30 ORDER BY cross_visit_conversion_rate DESC LIMIT 25")
    st.dataframe(seq[["antecedent_desc", "consequent_desc", "same_basket_confidence", "eligible_customers",
                      "converted_customers", "cross_visit_conversion_rate", "median_days_to_convert",
                      "conversion_uplift"]].style.format(
        {"same_basket_confidence": "{:.0%}", "cross_visit_conversion_rate": "{:.1%}",
         "median_days_to_convert": "{:.0f}", "conversion_uplift": "{:.1f}x"}),
        hide_index=True, use_container_width=True)
    st.caption("Customers who bought the first product without the second, and bought the second within 90 days. "
               "Uplift is vs. the share of all customers who ever bought it (conservative baseline).")

# --------------------------------------------------------------------- Cross-sell
with tabs[3]:
    camp = q("SELECT * FROM cross_sell_campaign_summary ORDER BY segment_order")
    c = st.columns(3)
    c[0].metric("Customers targeted", f"{camp.customers_targeted.sum():,}")
    c[1].metric("Recommendations", f"{camp.recommendations.sum():,}")
    c[2].metric("Expected incremental revenue", gbp(camp.expected_revenue.sum()))
    st.dataframe(camp[["segment", "segment_size", "customers_targeted", "avg_confidence", "avg_lift",
                       "complement_share", "expected_revenue", "most_recommended_product", "recommended_action"]]
                 .style.format({"avg_confidence": "{:.0%}", "avg_lift": "{:.1f}", "complement_share": "{:.0%}",
                                "expected_revenue": "£{:,.0f}"}), hide_index=True, use_container_width=True)
    segs = st.multiselect("Segments", camp.segment.tolist(), default=["At Risk", "Can't Lose Them"])
    if segs:
        recs = q(f"SELECT * FROM cross_sell_recommendations WHERE segment IN ({','.join('?' * len(segs))}) "
                 "ORDER BY customer_monetary DESC, customer_id, rec_rank", tuple(segs))
        st.dataframe(recs[["customer_id", "segment", "rec_rank", "recommended_product", "because_they_bought",
                           "confidence", "lift", "is_variant_pair", "expected_value"]],
                     hide_index=True, use_container_width=True, height=380)
        st.download_button("Download target list (CSV)", recs.to_csv(index=False).encode(),
                           file_name="cross_sell_targets.csv", mime="text/csv")

# --------------------------------------------------------------------- Cohorts
with tabs[4]:
    co = q("""SELECT strftime(cohort_month, '%Y-%m') AS cohort, months_since_acquisition, retention_rate
              FROM cohort_retention WHERE months_since_acquisition BETWEEN 1 AND 12""")
    heat = co.pivot(index="cohort", columns="months_since_acquisition", values="retention_rate")
    fc = px.imshow(heat, text_auto=".0%", color_continuous_scale=BLUE_SCALE, zmin=0, zmax=0.5, aspect="auto",
                   labels=dict(x="Months since first purchase", y="Acquisition cohort", color="retention"),
                   title="Monthly cohort retention")
    fc.update_layout(height=700, **LAYOUT)
    st.plotly_chart(fc, use_container_width=True)

# --------------------------------------------------------------------- SQL explorer
with tabs[5]:
    tables = q("SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' ORDER BY 1")
    st.caption("Read-only connection. Tables: " + ", ".join(f"`{t}`" for t in tables.table_name))
    sql = st.text_area("SQL", height=160, value=(
        "-- Which complements do Champions buy most often?\n"
        "SELECT recommended_product, COUNT(*) AS customers, ROUND(AVG(confidence), 2) AS avg_conf\n"
        "FROM cross_sell_recommendations\nWHERE segment = 'Champions' AND NOT is_variant_pair\n"
        "GROUP BY 1 ORDER BY 2 DESC LIMIT 10;"))
    if st.button("Run", type="primary"):
        if re.search(r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|COPY|ATTACH|INSTALL|LOAD|PRAGMA|SET)\b", sql, re.I):
            st.error("Only read queries are allowed here.")
        else:
            try:
                st.dataframe(get_con().execute(sql).df(), use_container_width=True)
            except duckdb.Error as e:
                st.error(str(e))
    with st.expander("SQL source files"):
        for f in sorted((Path(__file__).resolve().parent.parent / "sql").glob("*.sql")):
            st.markdown(f"**{f.name}**")
            st.code(f.read_text(), language="sql")
