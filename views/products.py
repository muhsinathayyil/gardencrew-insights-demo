import calendar

import pandas as pd
import plotly.express as px
import streamlit as st

from gardencrew import analytics as A
from gardencrew import ui
from gardencrew.util import inr

v = ui.version()
df = ui.sales(v)
ui.has_data(df)
month = ui.month_picker(df)

st.title("Products")
ui.warnings_banner()

span = st.segmented_control("Period", ["This month", "Last 3 months", "Last 12 months"], default="This month")
n = {"This month": 1, "Last 3 months": 3, "Last 12 months": 12}[span or "This month"]
start = month - (n - 1)
st.caption(f"{start.strftime('%b %Y')} – {month.strftime('%b %Y')}, compared with the {n} month{'s' if n > 1 else ''} before.")

p = A.product_table(df, start, month)
if p.empty:
    st.info("No sales in this period.")
    st.stop()

cats = sorted(p["category"].unique())
if len(cats) > 1:
    pick = st.multiselect("Category", cats, default=cats)
    p = p[p["category"].isin(pick)]

c = st.columns(3)
c[0].metric("Plants sold", f"{len(p):,}")
c[1].metric("Class A plants", f"{(p['abc'] == 'A').sum()}", help="The plants that together make ~80% of revenue")
c[2].metric("Rising / declining", f"{(p['trend'] == 'Rising').sum()} / {(p['trend'] == 'Declining').sum()}")

show = p[["product", "category", "units", "revenue", "share", "change", "units_per_week", "avg_price", "abc", "trend"]]
st.dataframe(show, hide_index=True, use_container_width=True, height=420, column_config={
    "product": "Plant", "category": "Category",
    **ui.fmt_table(show, money=["revenue", "avg_price"], ints=["units"], dec1=["units_per_week"]),
    "share": st.column_config.ProgressColumn("Share", format="percent", min_value=0, max_value=float(show["share"].max() or 1)),
    "change": st.column_config.NumberColumn("vs before", format="percent"),
    "units_per_week": st.column_config.NumberColumn("Units / week", format="%.1f"),
    "avg_price": st.column_config.NumberColumn("Avg price", format="AED %.0f"),
    "abc": st.column_config.TextColumn("Class", help="A = top ~80% of revenue, B = next 15%, C = last 5%"),
    "trend": "Trend",
})

st.subheader("Plant detail")
plant = st.selectbox("Plant", p["product"].tolist())
d = df[df["product"] == plant]
m = d.groupby(["month", "source"], as_index=False)["qty"].sum()
m["month_start"] = m["month"].dt.to_timestamp()
left, right = st.columns([3, 2])
with left:
    fig = px.bar(m, x="month_start", y="qty", color="source", color_discrete_map=ui.SOURCE_COLORS,
                 labels={"month_start": "", "qty": "Units sold", "source": "System"})
    fig.update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.1))
    st.plotly_chart(fig, use_container_width=True)
with right:
    s = A.seasonality(df, plant)
    if len(d["month"].unique()) >= 12 and not s.empty:
        sd = pd.DataFrame({"month": [calendar.month_abbr[i] for i in range(1, 13)], "index": s.values})
        fig = px.bar(sd, x="month", y="index", labels={"month": "", "index": "vs average month"})
        fig.add_hline(y=1, line_dash="dot", line_color="#999")
        fig.update_traces(marker_color=ui.GREEN)
        fig.update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0))
        st.plotly_chart(fig, use_container_width=True)
        peak = [calendar.month_name[i] for i in s.sort_values(ascending=False).index[:2]]
        st.caption(f"Seasonality: sells most in **{peak[0]}** and **{peak[1]}** (1.0 = an average month).")
    else:
        st.caption("Seasonality appears once there are 12 months of sales for this plant.")
top_c = d[d["doc_type"] == "sale"].groupby("customer")["amount"].sum().sort_values(ascending=False).head(5)
if len(top_c):
    st.caption("Top customers for this plant (all time): " + ", ".join(f"{c} ({inr(a)})" for c, a in top_c.items()))
