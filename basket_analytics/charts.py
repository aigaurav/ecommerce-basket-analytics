"""Static report figures (PNG) rendered from the warehouse.

Palette: validated reference palette (slots 1-2 pass all-pairs CVD checks),
one-hue blue ramp for magnitude, hairline recessive chrome, light mode.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.ticker import FuncFormatter, NullFormatter, PercentFormatter  # noqa: E402

from .config import FIGURES_DIR  # noqa: E402

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
SERIES_1 = "#2a78d6"   # blue
SERIES_2 = "#eb6834"   # orange
DEEMPH = "#c3c2b7"
BLUE_RAMP = ["#f0efec", "#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
SEQ = LinearSegmentedColormap.from_list("seq_blue", BLUE_RAMP)

plt.rcParams.update({
    "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE,
    "savefig.facecolor": SURFACE,
    "font.family": ["Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10,
    "text.color": INK,
    "axes.labelcolor": INK_2,
    "axes.edgecolor": AXIS,
    "axes.linewidth": 0.8,
    "axes.titlesize": 13,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.titlepad": 14,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "xtick.labelcolor": INK_2,
    "ytick.labelcolor": INK_2,
    "axes.grid": False,
    "grid.color": GRID,
    "grid.linewidth": 0.6,
    "legend.frameon": False,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

gbp = FuncFormatter(lambda v, _: f"£{v / 1e6:.1f}M" if abs(v) >= 1e6 else f"£{v / 1e3:.0f}k")


def _subtitle(ax, text: str) -> None:
    ax.text(0, 1.02, text, transform=ax.transAxes, color=INK_2, fontsize=9.5, va="bottom")


def _save(fig, name: str, out_dir: Path) -> Path:
    path = out_dir / name
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)
    return path


def monthly_revenue(con, out_dir: Path) -> Path:
    df = con.execute("SELECT * FROM kpi_monthly ORDER BY month").df()
    full = df[~df["is_partial_month"]]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.grid(axis="y")
    ax.set_axisbelow(True)
    ax.plot(full["month"], full["net_revenue"], color=SERIES_1, lw=2, marker="o", ms=4)
    peak = full.loc[full["net_revenue"].idxmax()]
    ax.annotate(f"Peak {peak['month']:%b %Y}\n£{peak['net_revenue'] / 1e6:.2f}M",
                (peak["month"], peak["net_revenue"]), xytext=(-70, -6), textcoords="offset points",
                color=INK, fontsize=9, ha="right", va="center")
    ax.yaxis.set_major_formatter(gbp)
    ax.set_ylim(0, None)
    ax.set_title("Net revenue by month", pad=26)
    _subtitle(ax, "Sales minus refunds. Q4 gift season peaks every year; Dec 2011 omitted (data ends 9 Dec).")
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    return _save(fig, "01_monthly_revenue.png", out_dir)


def segment_share(con, out_dir: Path) -> Path:
    df = con.execute("SELECT * FROM rfm_segment_summary ORDER BY segment_order DESC").df()
    fig, ax = plt.subplots(figsize=(10, 5.2))
    y = range(len(df))
    h = 0.38
    ax.barh([i + h / 2 + 0.01 for i in y], df["customer_share"], height=h, color=DEEMPH, label="Share of customers")
    ax.barh([i - h / 2 - 0.01 for i in y], df["revenue_share"], height=h, color=SERIES_1, label="Share of net revenue")
    ax.set_yticks(list(y), df["segment"])
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.grid(axis="x")
    ax.set_axisbelow(True)
    for i, (rs, seg) in enumerate(zip(df["revenue_share"], df["segment"], strict=False)):
        if seg in ("Champions", "Loyal Customers", "At Risk"):
            ax.text(rs + 0.008, i - h / 2, f"{rs:.0%}", va="center", fontsize=9, color=INK)
    ax.legend(loc="lower right", ncols=2, bbox_to_anchor=(1, 1.0), fontsize=9)
    ax.set_title("RFM segments: who brings the revenue", pad=30)
    _subtitle(ax, "Champions + Loyal are under half the base but ~86% of net revenue.")
    ax.tick_params(axis="y", length=0)
    return _save(fig, "02_rfm_segments.png", out_dir)


def rf_heatmap(con, out_dir: Path) -> Path:
    df = con.execute("SELECT * FROM rfm_grid").df()
    grid = df.pivot(index="f_score", columns="r_score", values="n_customers").sort_index(ascending=False)
    fig, ax = plt.subplots(figsize=(6.4, 5))
    im = ax.imshow(grid.values, cmap=SEQ, aspect="auto")
    ax.set_xticks(range(grid.shape[1]), [f"R{c}" for c in grid.columns])
    ax.set_yticks(range(grid.shape[0]), [f"F{r}" for r in grid.index])
    vmax = grid.values.max()
    for i in range(grid.shape[0]):
        for j in range(grid.shape[1]):
            v = grid.values[i, j]
            ax.text(j, i, f"{int(v):,}", ha="center", va="center", fontsize=9,
                    color="#ffffff" if v > vmax * 0.55 else INK)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    cb = fig.colorbar(im, ax=ax, shrink=0.8)
    cb.outline.set_visible(False)
    cb.set_label("customers", color=INK_2)
    ax.set_title("Customers by Recency x Frequency score", pad=26)
    _subtitle(ax, "Top-right = recent & frequent. Bottom-left = lapsed one-timers.")
    return _save(fig, "03_rf_heatmap.png", out_dir)


def top_rules(con, out_dir: Path, n: int = 12) -> Path:
    df = con.execute(f"""
        SELECT regexp_replace(description_a, '\\s+', ' ', 'g') || '  +  ' || regexp_replace(description_b, '\\s+', ' ', 'g') AS pair, lift,
               GREATEST(confidence_a_to_b, confidence_b_to_a) AS best_conf, n_ab
        FROM mba_pairs WHERE NOT is_variant_pair
        ORDER BY lift DESC LIMIT {n}""").df().iloc[::-1]
    fig, ax = plt.subplots(figsize=(10, 5.6))
    ax.barh(df["pair"].str.title(), df["lift"], color=SERIES_1, height=0.62)
    for i, (lift, conf) in enumerate(zip(df["lift"], df["best_conf"], strict=False)):
        ax.text(lift + 0.6, i, f"{lift:.0f}x  ·  {conf:.0%} conv.", va="center", fontsize=8.5, color=INK_2)
    ax.grid(axis="x")
    ax.set_axisbelow(True)
    ax.set_xlabel("Lift (x more often together than chance)")
    ax.set_title("Strongest complementary product pairs", pad=26)
    _subtitle(ax, "Colour/design variants excluded. 'conv.' = best same-basket confidence P(B | A).")
    ax.tick_params(axis="y", length=0, labelsize=8.5)
    ax.set_xlim(0, df["lift"].max() * 1.25)
    return _save(fig, "04_top_complement_pairs.png", out_dir)


def rules_scatter(con, out_dir: Path) -> Path:
    df = con.execute("SELECT support_ab, confidence, lift, is_variant_pair FROM mba_rules").df()
    fig, ax = plt.subplots(figsize=(9, 5.2))
    ax.grid(True)
    ax.set_axisbelow(True)
    for flag, color, label in ((True, SERIES_2, "Variant / same range"), (False, SERIES_1, "Complement")):
        d = df[df["is_variant_pair"] == flag]
        ax.scatter(d["support_ab"], d["confidence"], s=8 + d["lift"] * 1.2, color=color, alpha=0.55,
                   edgecolor=SURFACE, linewidth=0.5, label=label)
    ax.axhline(0.5, color=INK_2, lw=1, label="High-converting threshold (50%)")
    ax.set_xscale("log")
    ax.set_xticks([0.005, 0.0075, 0.01, 0.015, 0.02, 0.03])
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlabel("Support (share of baskets containing the pair)")
    ax.set_ylabel("Confidence P(B | A)")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1.0), ncols=3, fontsize=8.5, markerscale=1.2)
    ax.set_title(f"{len(df):,} association rules: support vs confidence", pad=44)
    ax.text(0, 1.10, "Marker size = lift. Variants dominate the high-confidence corner.", transform=ax.transAxes,
            color=INK_2, fontsize=9.5, va="bottom")
    return _save(fig, "05_rules_scatter.png", out_dir)


def cohort_heatmap(con, out_dir: Path, max_months: int = 12) -> Path:
    df = con.execute(f"""
        SELECT cohort_month, months_since_acquisition, retention_rate
        FROM cohort_retention WHERE months_since_acquisition BETWEEN 1 AND {max_months}
          AND cohort_month < DATE '2011-01-01'""").df()
    grid = df.pivot(index="cohort_month", columns="months_since_acquisition", values="retention_rate")
    fig, ax = plt.subplots(figsize=(10, 5.4))
    im = ax.imshow(grid.values, cmap=SEQ, aspect="auto", vmin=0, vmax=0.5)
    ax.set_xticks(range(grid.shape[1]), [f"+{c}" for c in grid.columns])
    ax.set_yticks(range(grid.shape[0]), [f"{d:%b %Y}" for d in grid.index])
    for i in range(grid.shape[0]):
        for j in range(grid.shape[1]):
            v = grid.values[i, j]
            if v == v:
                ax.text(j, i, f"{v:.0%}", ha="center", va="center", fontsize=7.5,
                        color="#ffffff" if v > 0.3 else INK)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.set_xlabel("Months since first purchase")
    cb = fig.colorbar(im, ax=ax, shrink=0.8, format=PercentFormatter(1, decimals=0))
    cb.outline.set_visible(False)
    ax.set_title("Monthly cohort retention (2010 cohorts)", pad=26)
    _subtitle(ax, "Share of each acquisition cohort that ordered again N months later.")
    return _save(fig, "06_cohort_retention.png", out_dir)


def cross_sell_value(con, out_dir: Path) -> Path:
    df = con.execute("SELECT * FROM cross_sell_campaign_summary ORDER BY expected_revenue").df()
    fig, ax = plt.subplots(figsize=(9, 4.4))
    ax.barh(df["segment"], df["expected_revenue"], color=SERIES_1, height=0.6)
    for i, (v, n) in enumerate(zip(df["expected_revenue"], df["customers_targeted"], strict=False)):
        ax.text(v + df["expected_revenue"].max() * 0.01, i, f"£{v:,.0f}  ·  {n:,} customers",
                va="center", fontsize=8.5, color=INK_2)
    ax.xaxis.set_major_formatter(gbp)
    ax.set_xlim(0, df["expected_revenue"].max() * 1.3)
    ax.grid(axis="x")
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.set_title("Cross-sell campaign: expected incremental revenue", pad=26)
    _subtitle(ax, "Top-3 rule-based recommendations per targeted customer x P(convert) x typical line value.")
    return _save(fig, "07_cross_sell_by_segment.png", out_dir)


def pareto(con, out_dir: Path) -> Path:
    df = con.execute("""
        SELECT product_percentile, cumulative_share FROM kpi_product_pareto
        UNION ALL SELECT 0, 0 ORDER BY 1""").df()
    fig, ax = plt.subplots(figsize=(7, 4.4))
    ax.grid(True)
    ax.set_axisbelow(True)
    ax.plot(df["product_percentile"], df["cumulative_share"], color=SERIES_1, lw=2)
    x80 = df.loc[df["cumulative_share"] >= 0.8, "product_percentile"].iloc[0]
    ax.plot([x80], [0.8], "o", color=SERIES_1, ms=8, mec=SURFACE, mew=2)
    ax.annotate(f"Top {x80:.0%} of products\n= 80% of revenue", (x80, 0.8), xytext=(18, -30),
                textcoords="offset points", fontsize=9, color=INK)
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_xlabel("Share of products (ranked by revenue)")
    ax.set_ylabel("Cumulative share of revenue")
    ax.set_title("Product revenue concentration (Pareto)", pad=26)
    _subtitle(ax, "ABC classes: A = first 80% of revenue, B = next 15%, C = tail.")
    return _save(fig, "08_product_pareto.png", out_dir)


def render_all(con: duckdb.DuckDBPyConnection, out_dir: Path = FIGURES_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    return [f(con, out_dir) for f in (monthly_revenue, segment_share, rf_heatmap, top_rules,
                                      rules_scatter, cohort_heatmap, cross_sell_value, pareto)]
