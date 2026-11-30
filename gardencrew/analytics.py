"""Sales, product-movement and stock-health numbers. All figures are computed here, never by AI."""
import pandas as pd

from . import db


def load_sales(conn):
    df = pd.read_sql_query(
        """
        SELECT s.source, s.date, s.doc_id, s.doc_number, s.doc_type, s.customer, s.qty,
               -- Zoho with VAT when chosen in settings (Garden Crew's choice); Vyapar exports have no VAT.
               CASE WHEN s.source = 'zoho' AND ? = 'with_vat' AND s.amount_with_tax IS NOT NULL
                    THEN s.amount_with_tax ELSE s.amount END AS amount,
               s.amount AS amount_before_vat,
               s.item_name, COALESCE(p.name, s.item_name) AS product, p.id AS product_id,
               COALESCE(p.category, 'Uncategorised') AS category, COALESCE(l.status, 'unlinked') AS link_status
        FROM sales_lines s
        LEFT JOIN item_links l ON l.source = s.source AND l.item_key = s.item_key
        LEFT JOIN products p ON p.id = l.product_id
        WHERE s.date >= ?
          -- Zoho lines typed without an item (landscaping contracts etc.) aren't product sales;
          -- Zoho's own Sales by Item report leaves them out too.
          AND NOT (s.source = 'zoho' AND s.item_key LIKE 'n:%')
        """,
        conn,
        params=(db.get_setting(conn, "zoho_amounts"), db.get_setting(conn, "data_start")),
        parse_dates=["date"],
    )
    # Categories that aren't product sales (e.g. delivery charges, Zoho account "Other Charges").
    excluded = [c.strip() for c in (db.get_setting(conn, "exclude_categories") or "").split(",") if c.strip()]
    df = df[~df["category"].isin(excluded)].reset_index(drop=True)
    df["month"] = df["date"].dt.to_period("M")
    df["order_key"] = df["source"] + ":" + df["doc_id"].fillna(df["date"].astype(str) + df["customer"].fillna(""))
    return df


def data_end(df):
    return df["date"].max() if len(df) else pd.Timestamp.today().normalize()


def full_start(df):
    """First month each system covers completely (a first sale in the first week counts as a full month)."""
    firsts = df.groupby("source")["date"].min()
    return {s: (d.to_period("M") if d.day <= 7 else d.to_period("M") + 1) for s, d in firsts.items()}


def full_sources(df, month, starts=None):
    """Systems with a complete month of data in `month`."""
    starts = starts or full_start(df)
    present = set(df.loc[df["month"] == month, "source"].unique())
    return {s for s in present if starts.get(s) is not None and starts[s] <= month}


def months_available(df):
    if df.empty:
        return []
    return list(pd.period_range(df["month"].min(), df["month"].max(), freq="M"))[::-1]


def month_kpis(df, month):
    def agg(m, sources=None):
        d = df[df["month"] == m]
        if sources is not None:
            d = d[d["source"].isin(sources)]
        sales = d[d["doc_type"] == "sale"]
        return {
            "revenue": d["amount"].sum(),
            "units": d["qty"].sum(),
            "orders": sales["order_key"].nunique(),
            "returns": -d.loc[d["doc_type"] == "return", "amount"].sum(),
            "customers": sales["customer"].nunique(),
        }

    starts = full_start(df)

    def sources_in(m):
        return full_sources(df, m, starts)

    cur = agg(month)
    out = dict(cur)
    out["aov"] = cur["revenue"] / cur["orders"] if cur["orders"] else 0
    out["notes"] = []
    here = sources_in(month)
    for k, base_m in (("vs_prev", month - 1), ("vs_ly", month - 12)):
        there = sources_in(base_m)
        common = here & there
        base = agg(base_m, common) if common else None
        out[k] = (agg(month, common)["revenue"] / base["revenue"] - 1) if base and base["revenue"] else None
        out[k.replace("vs_", "") + "_revenue"] = agg(base_m)["revenue"]
        gaps = [(base_m, here - there), (month, there - here)]
        gaps = [(m, s) for m, s in gaps if s]
        if common and gaps:
            why = "; ".join(f"{m.strftime('%b %Y')} has no full-month {', '.join(sorted(x.title() for x in s))} data" for m, s in gaps)
            out["notes"].append(
                f"Change vs {base_m.strftime('%b %Y')} counts {', '.join(sorted(s.title() for s in common))} only ({why})."
            )
    out["ly_revenue"] = out.pop("ly_revenue", 0)
    out["prev_revenue"] = out.pop("prev_revenue", 0)
    present = set(df.loc[df["month"] == month, "source"].unique())
    firsts = df.groupby("source")["date"].min()
    for s in sorted(present - here):
        out["notes"].append(f"{month.strftime('%B %Y')} has {s.title()} data only from {firsts[s]:%d %b}, so it's a part month and is left out of the % changes.")
    for s in sorted(set(df["source"].unique()) - present):
        if firsts[s].to_period("M") > month:
            out["notes"].append(f"{month.strftime('%B %Y')} has no {s.title()} data ({s.title()} starts {firsts[s]:%b %Y}).")
    by_source = df[df["month"] == month].groupby("source")["amount"].sum()
    out["by_source"] = by_source.to_dict()
    return out


def history_months(df):
    """Full months of sales history available."""
    if df.empty:
        return 0
    end = data_end(df)
    last_full = end.to_period("M") if end.day == end.days_in_month else end.to_period("M") - 1
    return max(0, (last_full - df["month"].min()).n + 1)


def monthly_trend(df, months=24):
    if df.empty:
        return pd.DataFrame(columns=["month", "source", "revenue", "units"])
    t = df.groupby(["month", "source"], as_index=False).agg(revenue=("amount", "sum"), units=("qty", "sum"))
    last = df["month"].max()
    t = t[t["month"] > last - months]
    t["month_start"] = t["month"].dt.to_timestamp()
    return t


def comparable_sources(df, months_a, months_b):
    """Systems with data in every month of both windows, so a comparison is like-for-like."""
    starts = full_start(df)
    sets = [full_sources(df, m, starts) for m in list(months_a) + list(months_b)]
    return set.intersection(*sets) if sets else set()


def _months(start, end):
    return list(pd.period_range(start, end, freq="M"))


def product_table(df, start, end):
    """Per product for the months start..end (inclusive Periods), vs the same-length period before.
    The comparison only uses systems that have data in all of those months."""
    span = (end - start).n + 1
    cur = df[(df["month"] >= start) & (df["month"] <= end)]
    prev = df[(df["month"] >= start - span) & (df["month"] < start)]
    if cur.empty:
        return pd.DataFrame()
    common = comparable_sources(df, _months(start, end), _months(start - span, start - 1))
    cur_c, prev = cur[cur["source"].isin(common)], prev[prev["source"].isin(common)]
    t = cur.groupby(["product", "category"], as_index=False).agg(
        units=("qty", "sum"), revenue=("amount", "sum"), orders=("order_key", "nunique")
    )
    cmp_ = cur_c.groupby("product").agg(cmp_revenue=("amount", "sum"), cmp_units=("qty", "sum"))
    t = t.merge(cmp_, on="product", how="left")
    t = t.merge(prev.groupby("product")["amount"].sum().rename("prev_revenue"), on="product", how="left")
    t = t.merge(prev.groupby("product")["qty"].sum().rename("prev_units"), on="product", how="left")
    if not common:
        t["prev_units"] = float("nan")
        t["cmp_units"] = float("nan")
    t["avg_price"] = t["revenue"] / t["units"].where(t["units"] != 0)
    t["change"] = t["cmp_revenue"] / t["prev_revenue"].where(t["prev_revenue"] > 0) - 1
    weeks = max(span * 30.4 / 7, 1)
    t["units_per_week"] = t["units"] / weeks
    t = t.sort_values("revenue", ascending=False).reset_index(drop=True)
    total = t["revenue"].clip(lower=0).sum()
    t["share"] = t["revenue"].clip(lower=0) / total if total else 0
    cum = t["share"].cumsum()
    t["abc"] = ["A" if c - s < 0.80 else ("B" if c - s < 0.95 else "C") for c, s in zip(cum, t["share"])]
    if common:
        t["trend"] = [trend_label(u, p) for u, p in zip(t["cmp_units"].fillna(0), t["prev_units"])]
    else:
        t["trend"] = "–"  # nothing earlier to compare with
    return t.drop(columns=["cmp_revenue", "cmp_units"])


def trend_label(units, prev_units):
    if pd.isna(prev_units) or prev_units <= 0:
        return "New" if units > 0 else "–"
    ch = units / prev_units - 1
    if ch > 0.15:
        return "Rising"
    if ch < -0.15:
        return "Declining"
    return "Steady"


def momentum(df, end, window=3):
    """Last `window` months vs the `window` before, per product (units), like-for-like systems only."""
    common = comparable_sources(df, _months(end - window + 1, end), _months(end - 2 * window + 1, end - window))
    if not common:
        return pd.DataFrame(columns=["product", "recent", "before", "change", "trend"])
    d = df[df["source"].isin(common)]
    a = d[(d["month"] > end - window) & (d["month"] <= end)].groupby("product")["qty"].sum()
    b = d[(d["month"] > end - 2 * window) & (d["month"] <= end - window)].groupby("product")["qty"].sum()
    t = pd.concat([a.rename("recent"), b.rename("before")], axis=1).fillna(0)
    t["change"] = t["recent"] / t["before"].where(t["before"] > 0) - 1
    t["trend"] = [trend_label(r, p) for r, p in zip(t["recent"], t["before"])]
    return t.reset_index().rename(columns={"index": "product"})


def seasonality(df, product=None):
    """Average share of a year's units sold in each calendar month (1.0 = an average month)."""
    d = df if product is None else df[df["product"] == product]
    if d.empty:
        return pd.Series(dtype=float)
    m = d.groupby("month")["qty"].sum()
    full = m.reindex(pd.period_range(m.index.min(), m.index.max(), freq="M"), fill_value=0)
    by_cal = full.groupby(full.index.month).mean()
    mean = by_cal.mean()
    return (by_cal / mean).reindex(range(1, 13)) if mean else by_cal


def load_stock(conn):
    mode = db.get_setting(conn, "stock_mode")
    st = pd.read_sql_query(
        """SELECT s.source, s.qty, s.value, s.as_of, COALESCE(p.name, s.item_name) AS product, p.id AS product_id
           FROM stock_levels s
           LEFT JOIN item_links l ON l.source = s.source AND l.item_key = s.item_key
           LEFT JOIN products p ON p.id = l.product_id""",
        conn,
    )
    if mode in ("zoho", "vyapar"):
        st = st[st["source"] == mode]
    return st.groupby(["product", "product_id"], as_index=False, dropna=False).agg(
        stock=("qty", "sum"), stock_value=("value", lambda v: v.sum(min_count=1)), as_of=("as_of", "max")
    )


def stock_health(conn, df):
    stock = load_stock(conn)
    end = data_end(df)
    dead_days = db.num_setting(conn, "dead_days")
    low_days = db.num_setting(conn, "low_cover_days")
    recent = df[df["date"] > end - pd.Timedelta(days=90)].groupby("product")["qty"].sum() / 90
    last_sale = df[df["doc_type"] == "sale"].groupby("product")["date"].max()
    t = stock.merge(recent.rename("per_day"), left_on="product", right_index=True, how="left")
    t = t.merge(last_sale.rename("last_sale"), left_on="product", right_index=True, how="left")
    t["per_day"] = t["per_day"].fillna(0).clip(lower=0)
    t["days_cover"] = t["stock"] / t["per_day"].where(t["per_day"] > 0)
    t["days_since_sale"] = (end - t["last_sale"]).dt.days

    def status(r):
        if r["stock"] <= 0:
            return "Out of stock" if r["per_day"] > 0 else "No stock"
        if pd.isna(r["days_since_sale"]) or r["days_since_sale"] >= dead_days:
            return "Dead stock"
        if not pd.isna(r["days_cover"]) and r["days_cover"] < low_days:
            return "Low"
        if not pd.isna(r["days_cover"]) and r["days_cover"] > 180:
            return "Overstocked"
        return "Healthy"

    t["status"] = t.apply(status, axis=1)
    order = {"Out of stock": 0, "Low": 1, "Dead stock": 2, "Overstocked": 3, "Healthy": 4, "No stock": 5}
    return t.sort_values(by=["status", "days_cover"], key=lambda s: s.map(order) if s.name == "status" else s).reset_index(drop=True)


def data_quality(conn):
    q = {}
    q["review_links"] = conn.execute("SELECT COUNT(*) FROM item_links WHERE status = 'review'").fetchone()[0]
    q["products"] = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    q["no_grow_time"] = conn.execute(
        "SELECT COUNT(*) FROM products WHERE active = 1 AND grow_weeks IS NULL"
    ).fetchone()[0]
    for src in ("zoho", "vyapar"):
        r = conn.execute("SELECT MIN(date), MAX(date), COUNT(*) FROM sales_lines WHERE source = ?", (src,)).fetchone()
        q[src] = {"from": r[0], "to": r[1], "lines": r[2]}
    return q
