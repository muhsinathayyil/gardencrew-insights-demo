import pandas as pd
import plotly.express as px
import streamlit as st

from gardencrew import period_report as P
from gardencrew import ui
from gardencrew.util import inr, short_inr

v = ui.version()
df = ui.sales(v)
ui.has_data(df)
conn = ui.get_conn()

st.title("Sales analysis")
ui.warnings_banner()

last = df["date"].max().date()
first = df["date"].min().date()
default_start = max(first, (pd.Timestamp(last).to_period("M") - 3).to_timestamp().date())
c = st.columns([1, 1, 3])
start = c[0].date_input("From", value=default_start, min_value=first, max_value=last, format="DD/MM/YYYY")
end = c[1].date_input("To", value=last, min_value=first, max_value=last, format="DD/MM/YYYY")
if start > end:
    st.error("'From' must be on or before 'To'.")
    st.stop()

rep = P.build_with_items(conn, start, end, df)
if rep is None:
    st.info("No sales in these dates.")
    st.stop()

with c[2]:
    st.write("")
    st.download_button(
        "⬇️ Download Excel analysis", P.to_excel(rep),
        f"Garden Crew sales analysis {start:%d %b %Y} - {end:%d %b %Y}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary",
    )

k = st.columns(5)
k[0].metric("Total sales", short_inr(rep["total"]), help=inr(rep["total"]))
k[1].metric("Before VAT", short_inr(rep["before_vat"]), help=inr(rep["before_vat"]))
k[2].metric("Units sold", f"{rep['units']:,.0f}")
k[3].metric("Items sold", f"{rep['items']:,}")
k[4].metric("Items making 80% of sales", rep["items_80"])

st.subheader("Key answers")
for q, a in rep["answers"]:
    st.markdown(f"**{q}** {a}")

left, right = st.columns(2)
with left:
    st.subheader("Sales by month")
    m = rep["months"].reset_index()
    m["label"] = m["month"].map(rep["month_label"])
    long = m.melt(id_vars="label", value_vars=["zoho", "vyapar"], var_name="System", value_name="AED")
    fig = px.bar(long, x="label", y="AED", color="System", color_discrete_map=ui.SOURCE_COLORS, labels={"label": ""})
    fig.update_layout(height=340, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.1))
    fig.update_yaxes(tickformat=",.0f")
    st.plotly_chart(fig, use_container_width=True)
with right:
    st.subheader("Share of sales vs share of units")
    cat = rep["cat"]
    long = cat.melt(id_vars="category", value_vars=["share_sales", "share_units"], var_name="Measure", value_name="Share")
    long["Measure"] = long["Measure"].map({"share_sales": "Share of sales", "share_units": "Share of units"})
    fig = px.bar(long, x="category", y="Share", color="Measure", barmode="group", labels={"category": ""},
                 color_discrete_sequence=[ui.GREEN, "#8dbf5a"])
    fig.update_layout(height=340, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.1))
    fig.update_yaxes(tickformat=".0%")
    st.plotly_chart(fig, use_container_width=True)

a, b = st.columns(2)
with a:
    st.subheader("By category")
    st.dataframe(cat[["category", "sales", "share_sales", "share_units", "units", "avg_price", "items"]], hide_index=True,
                 use_container_width=True, column_config={"category": "Category", "sales": st.column_config.NumberColumn("Sales", format="AED %,.0f"),
                                                          "share_sales": st.column_config.NumberColumn("Share of sales", format="percent"),
                                                          "share_units": st.column_config.NumberColumn("Share of units", format="percent"),
                                                          "units": st.column_config.NumberColumn("Units", format="%,.0f"),
                                                          "avg_price": st.column_config.NumberColumn("Avg price", format="AED %,.2f"),
                                                          "items": "Items"})
with b:
    st.subheader("By price per unit")
    st.dataframe(rep["band"][["band", "sales", "share_sales", "share_units", "units", "items"]], hide_index=True,
                 use_container_width=True, column_config={"band": "Price band", "sales": st.column_config.NumberColumn("Sales", format="AED %,.0f"),
                                                          "share_sales": st.column_config.NumberColumn("Share of sales", format="percent"),
                                                          "share_units": st.column_config.NumberColumn("Share of units", format="percent"),
                                                          "units": st.column_config.NumberColumn("Units", format="%,.0f"), "items": "Items"})

st.subheader("Category by month")
cm = rep["cat_month"].copy()
cm.columns = [rep["month_label"].get(x, str(x)) for x in cm.columns]
st.dataframe(cm.reset_index(), hide_index=True, use_container_width=True,
             column_config={col: st.column_config.NumberColumn(col, format="AED %,.0f") for col in cm.columns})

st.subheader("Top items")
top_cols = {"product": "Item", "category": "Category", "units": st.column_config.NumberColumn("Units", format="%,.0f"),
            "sales": st.column_config.NumberColumn("Sales", format="AED %,.0f"),
            "share": st.column_config.NumberColumn("Share of sales", format="percent")}
tabs = st.tabs(["By sales value", "By units"] + [f"{c} – top 10" for c in rep["top_by_cat"]] + [f"Slow movers ({len(rep['slow'])})"])
for t, data in zip(tabs, [rep["top_value"], rep["top_units"], *rep["top_by_cat"].values(), rep["slow"]]):
    with t:
        st.dataframe(data, hide_index=True, use_container_width=True, column_config=top_cols)

st.subheader("All items")
g = rep["master"]
search = st.text_input("Search items", placeholder="e.g. Bougainvillea")
show = g[g["product"].str.contains(search, case=False, na=False)] if search else g
st.dataframe(show[["rank", "product", "category", "units", "sales", "avg_price", "share", "cum_share", "band", "zoho_names", "vyapar_names"]],
             hide_index=True, use_container_width=True, height=480,
             column_config={"rank": "Rank", "product": "Item", "category": "Category",
                            "units": st.column_config.NumberColumn("Units", format="%,.0f"),
                            "sales": st.column_config.NumberColumn("Sales", format="AED %,.2f"),
                            "avg_price": st.column_config.NumberColumn("Avg price", format="AED %,.2f"),
                            "share": st.column_config.NumberColumn("Share", format="percent"),
                            "cum_share": st.column_config.NumberColumn("Cumulative", format="percent"),
                            "band": "Price band", "zoho_names": "Name in Zoho", "vyapar_names": "Name in Vyapar"})

with st.expander("Data notes", expanded=True):
    for n in rep["notes"]:
        st.markdown("- " + n)
