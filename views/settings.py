import streamlit as st

from gardencrew import db, mapping, ui

conn = ui.get_conn()
st.title("Plants & settings")

st.header("Plants", divider="green")
st.caption(
    "Grow time and typical loss drive the production plan. Leave blank to use the defaults below. "
    "Untick **Active** for things that aren't grown (pots, soil) or are discontinued: they stay in sales reports "
    "but leave the production plan."
)
p = mapping.products_df(conn)
edited = st.data_editor(
    p, hide_index=True, use_container_width=True, height=460, disabled=["id", "name", "sources"],
    column_config={
        "id": None, "name": "Plant",
        "category": st.column_config.TextColumn("Category", help="e.g. Indoor, Flowering, Fruit, Supplies"),
        "grow_weeks": st.column_config.NumberColumn("Grow time (weeks)", min_value=0, max_value=156, step=1),
        "loss_pct": st.column_config.NumberColumn("Typical loss %", min_value=0, max_value=90, step=1),
        "active": st.column_config.CheckboxColumn("Active"),
        "sources": "Sold through",
    },
    key="plants_editor",
)
if st.button("Save plants", type="primary"):
    mapping.update_products(conn, edited)
    ui.bump()
    st.success("Saved.")

st.header("Defaults", divider="gray")
with st.form("settings"):
    c = st.columns(3)
    grow = c[0].number_input("Default grow time (weeks)", 1, 156, int(db.num_setting(conn, "default_grow_weeks")))
    loss = c[1].number_input("Default loss %", 0, 90, int(db.num_setting(conn, "default_loss_pct")))
    cover = c[2].number_input("New batch should cover (weeks of sales)", 1, 26, int(db.num_setting(conn, "cover_weeks")))
    c = st.columns(3)
    modes = {"sum": "Zoho + Vyapar added together", "zoho": "Zoho only", "vyapar": "Vyapar only"}
    mode = c[0].selectbox("Stock to count", list(modes), format_func=modes.get, index=list(modes).index(db.get_setting(conn, "stock_mode")),
                          help="Garden Crew keeps the correct stock in Vyapar, so this is set to Vyapar only. "
                               "Zoho stock is then not read during syncs (saves API calls).")
    dead = c[1].number_input("Dead stock after (days without a sale)", 14, 365, int(db.num_setting(conn, "dead_days")))
    low = c[2].number_input("Low stock below (days of cover)", 1, 90, int(db.num_setting(conn, "low_cover_days")))
    start = st.date_input("Use data from", db.data_start(conn), format="DD/MM/YYYY",
                          help="Everything before this date is ignored in Zoho syncs, Vyapar uploads and all reports.")
    if st.form_submit_button("Save settings"):
        for k, val in [("default_grow_weeks", grow), ("default_loss_pct", loss), ("cover_weeks", cover),
                       ("stock_mode", mode), ("dead_days", dead), ("low_cover_days", low), ("data_start", start.isoformat())]:
            db.set_setting(conn, k, val)
        ui.bump()
        st.success("Saved.")
