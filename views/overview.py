import plotly.express as px
import streamlit as st

from gardencrew import analytics as A
from gardencrew import ui
from gardencrew.util import inr, pct, short_inr

v = ui.version()
df = ui.sales(v)
ui.has_data(df)
month = ui.month_picker(df)

st.title(f"Dashboard · {month.strftime('%B %Y')}")
ui.warnings_banner()

k = A.month_kpis(df, month)
c = st.columns(5)
c[0].metric("Revenue", short_inr(k["revenue"]), pct(k["vs_prev"]) + " vs last month" if k["vs_prev"] is not None else None)
c[1].metric("vs same month last year", pct(k["vs_ly"]),
            help=f"{(month - 12).strftime('%b %Y')}: {inr(k['ly_revenue'])}" if k["ly_revenue"] else "No data for last year yet")
c[2].metric("Plants sold", f"{k['units']:,.0f}")
c[3].metric("Orders", f"{k['orders']:,}", help="Invoices with at least one sale line")
c[4].metric("Average order", inr(k["aov"]))
for note in k["notes"]:
    st.caption("ℹ️ " + note)

left, right = st.columns([3, 2])
with left:
    st.subheader("Monthly revenue by system")
    t = A.monthly_trend(df, 24)
    fig = px.bar(t, x="month_start", y="revenue", color="source", color_discrete_map=ui.SOURCE_COLORS,
                 labels={"month_start": "", "revenue": "Sales (AED)", "source": "System"})
    fig.update_layout(height=340, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.08), bargap=0.2)
    fig.update_yaxes(tickformat=",.0f")
    st.plotly_chart(fig, use_container_width=True)
with right:
    st.subheader("Top 5 plants this month")
    p = A.product_table(df, month, month)
    if p.empty:
        st.caption("No sales this month.")
    else:
        top = p.head(5)[["product", "units", "revenue", "change"]]
        st.dataframe(top, hide_index=True, use_container_width=True, column_config={
            "product": "Plant", **ui.fmt_table(top, money=["revenue"], ints=["units"]),
            "change": st.column_config.NumberColumn("vs last month", format="percent"),
        })
        st.caption(f"The top 5 made {p.head(5)['share'].sum():.0%} of this month's sales.")

st.subheader("Needs attention")
a, b, c3 = st.columns(3)
plan = ui.plan(v)
stock = ui.stock_health(v)
with a:
    st.markdown("**🌱 Start growing now**")
    go = plan[plan["start_qty"] > 0].head(6) if not plan.empty else plan
    if go.empty:
        st.caption("Nothing urgent.")
    for r in go.itertuples():
        st.markdown(f"- **{r.start_qty:,}** × {r.product} · ready {r.ready_on:%d %b}")
with b:
    st.markdown("**📦 Low or out of stock**")
    low = stock[stock["status"].isin(["Out of stock", "Low"])].head(6)
    if low.empty:
        st.caption("All good.")
    for r in low.itertuples():
        cover = "out" if r.stock <= 0 else f"{r.days_cover:.0f} days left"
        st.markdown(f"- {r.product} · {cover}")
with c3:
    st.markdown("**💤 Not selling (90+ days)**")
    dead = stock[stock["status"] == "Dead stock"].head(6)
    if dead.empty:
        st.caption("None.")
    for r in dead.itertuples():
        st.markdown(f"- {r.product} · {r.stock:,.0f} in stock ({short_inr(r.stock_value)})")
