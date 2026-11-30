import streamlit as st

from gardencrew import report as R
from gardencrew import ui

v = ui.version()
df = ui.sales(v)
ui.has_data(df)
month = ui.month_picker(df)
conn = ui.get_conn()

st.title(f"Monthly report · {month.strftime('%B %Y')}")
ui.warnings_banner()


@st.cache_data(show_spinner="Building the report…")
def build(_v, month_str):
    rep = R.build(conn, month, df)
    return rep, R.to_pdf(rep), R.to_excel(rep)


rep, pdf, xlsx = build(v, str(month))
name = f"GardenCrew_report_{month.strftime('%Y-%m')}"
c = st.columns([1, 1, 4])
c[0].download_button("⬇️ PDF report", pdf, f"{name}.pdf", "application/pdf", type="primary")
c[1].download_button("⬇️ Excel workbook", xlsx, f"{name}.xlsx",
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

st.subheader("Summary")
for line in rep["summary"]:
    st.markdown(f"- {line}")
st.caption("Every number above is calculated directly from the Zoho and Vyapar data; nothing is estimated by AI.")

p = rep["products"]
if not p.empty:
    left, right = st.columns(2)
    cfg = {"product": "Plant", "units": st.column_config.NumberColumn("Units", format="%.0f"),
           "revenue": st.column_config.NumberColumn("Revenue", format="AED %.0f"),
           "change": st.column_config.NumberColumn("vs last month", format="percent")}
    with left:
        st.markdown("**Top 5**")
        st.dataframe(p.head(5)[["product", "units", "revenue", "change"]], hide_index=True, use_container_width=True, column_config=cfg)
    with right:
        st.markdown("**Bottom 5 (still selling)**")
        st.dataframe(p[p["units"] > 0].tail(5).iloc[::-1][["product", "units", "revenue", "change"]], hide_index=True,
                     use_container_width=True, column_config=cfg)
