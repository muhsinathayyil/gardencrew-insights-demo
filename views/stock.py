import pandas as pd
import streamlit as st

from gardencrew import db, ui
from gardencrew.util import short_inr

v = ui.version()
df = ui.sales(v)
ui.has_data(df)
conn = ui.get_conn()

st.title("Stock health")
ui.warnings_banner()
t = ui.stock_health(v)
if t.empty:
    st.info("No stock levels yet. Sync Zoho or upload the Vyapar stock summary in **Data & sync**.")
    st.stop()

mode = db.get_setting(conn, "stock_mode")
as_of = pd.to_datetime(t["as_of"].max())
counted = {"sum": "Zoho + Vyapar stock together", "zoho": "Zoho stock only", "vyapar": "Vyapar stock only"}[mode]
last_sale_day = df["date"].max()
st.caption(
    f"Stock as of **{as_of:%d %b %Y}** · {counted} (change in Plants & settings) · "
    "sales rate = average of the last 90 days · value at purchase price."
)
if last_sale_day > as_of:
    st.info(f"Sales are loaded up to {last_sale_day:%d %b %Y}, but stock is from {as_of:%d %b %Y}. "
            "Anything sold since then isn't taken off these stock figures. Upload a fresh Vyapar Stock Summary in "
            "**Data & sync** for current figures.")

counts = t["status"].value_counts()
priced = t[t["stock"] > 0]["stock_value"].notna()
c = st.columns(5)
c[0].metric("Stock value", short_inr(t["stock_value"].sum()),
            help=f"Only {int(priced.sum())} of {len(priced)} items in stock have a purchase price; "
                 "the rest (mostly Nursery) have no value recorded, so they aren't included.")
c[1].metric("Out of stock", int(counts.get("Out of stock", 0)))
c[2].metric("Low (< 2 weeks)", int(counts.get("Low", 0)))
c[3].metric("Dead stock", int(counts.get("Dead stock", 0)), help=short_inr(t.loc[t["status"] == "Dead stock", "stock_value"].sum()) + " tied up")
c[4].metric("Overstocked (> 6 months)", int(counts.get("Overstocked", 0)))

statuses = ["Out of stock", "Low", "Dead stock", "Overstocked", "Healthy", "No stock"]
pick = st.pills("Show", statuses, default=["Out of stock", "Low", "Dead stock", "Overstocked", "Healthy"], selection_mode="multi")
show = t[t["status"].isin(pick or statuses)][["product", "status", "stock", "stock_value", "per_day", "days_cover", "days_since_sale", "last_sale"]]
st.dataframe(show, hide_index=True, use_container_width=True, height=520, column_config={
    "product": "Plant", "status": "Status",
    "stock": st.column_config.NumberColumn("In stock", format="%.0f"),
    "stock_value": st.column_config.NumberColumn("Value", format="AED %.0f"),
    "per_day": st.column_config.NumberColumn("Sold / day", format="%.1f"),
    "days_cover": st.column_config.NumberColumn("Days of cover", format="%.0f"),
    "days_since_sale": st.column_config.NumberColumn("Days since sale", format="%.0f"),
    "last_sale": st.column_config.DateColumn("Last sale", format="DD MMM YYYY"),
})
st.download_button("Download as CSV", show.to_csv(index=False).encode(), "stock_health.csv", "text/csv")
