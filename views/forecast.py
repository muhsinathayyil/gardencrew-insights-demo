import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from gardencrew import db, ui
from gardencrew import forecast as F

v = ui.version()
df = ui.sales(v)
ui.has_data(df)
conn = ui.get_conn()

st.title("Forecast & production")
ui.warnings_banner()
fc_long, fc_sum = ui.forecasts(v)
if fc_long.empty:
    st.info("Not enough recent sales to forecast yet.")
    st.stop()
last = F.last_full_month(df)

tab_plan, tab_fc, tab_batches = st.tabs(["🌱 What to grow", "📈 Demand forecast", "🪴 Batches growing"])

with tab_plan:
    plan = ui.plan(v)
    cover = db.get_setting(conn, "cover_weeks")
    st.caption(
        f"How many to start **today** so stock lasts until a new batch is saleable, plus {cover} more weeks of sales. "
        "Accounts for current stock, batches already growing, each plant's grow time and typical losses. "
        "Plants marked * use the default grow time / loss % — set real values in **Plants & settings**."
    )
    only = st.toggle("Only plants that need starting", value=True)
    p = plan[plan["start_qty"] > 0] if only else plan
    p = p.assign(product=[f"{n} *" if d else n for n, d in zip(p["product"], p["uses_defaults"])])
    st.dataframe(
        p[["product", "start_qty", "ready_on", "stock", "growing", "demand_until_ready", "demand_after_ready", "grow_weeks", "loss_pct", "note"]],
        hide_index=True, use_container_width=True, height=460,
        column_config={
            "product": "Plant",
            "start_qty": st.column_config.NumberColumn("Start now", format="%d"),
            "ready_on": st.column_config.DateColumn("Ready on", format="DD MMM YYYY"),
            "stock": st.column_config.NumberColumn("In stock", format="%.0f"),
            "growing": st.column_config.NumberColumn("Growing", format="%.0f"),
            "demand_until_ready": st.column_config.NumberColumn("Sales until ready", format="%d"),
            "demand_after_ready": st.column_config.NumberColumn(f"Sales in {cover} wks after", format="%d"),
            "grow_weeks": st.column_config.NumberColumn("Grow wks", format="%.0f"),
            "loss_pct": st.column_config.NumberColumn("Loss %", format="%.0f"),
            "note": "Note",
        },
    )
    st.download_button("Download plan (CSV)", plan.to_csv(index=False).encode(), "production_plan.csv", "text/csv")

with tab_fc:
    st.caption(
        f"Forecast for the next 6 months, based on sales up to {last.strftime('%B %Y')}. For each plant the method that "
        "best predicted its own last 3 months is used; the shaded band is the likely range (~80%)."
    )
    hist = F.history_by_source(df)
    if min(n for _, n in hist.values()) < 12:
        detail = ", ".join(f"{s.title()} {n} months (from {m.strftime('%b %Y')})" for s, (m, n) in sorted(hist.items()))
        st.info(
            f"History available: {detail}. Each system is forecast from its own first full month and the two are added "
            "together. That's enough to follow recent trends, but not yet to learn peaks that repeat every year. "
            "Seasonal methods switch on automatically once 12–15 months exist, so treat forecasts for the busiest "
            "and quietest months of the year with care until then."
        )
    plant = st.selectbox("Plant", fc_sum.sort_values("next_3_months", ascending=False)["product"].tolist())
    hist = F.product_series(df, plant, last).tail(24)
    f = fc_long[fc_long["product"] == plant]
    x_h = hist.index.to_timestamp()
    x_f = f["month"].dt.to_timestamp()
    fig = go.Figure()
    fig.add_bar(x=x_h, y=hist.values, name="Sold", marker_color="#9bbf9f")
    fig.add_scatter(x=list(x_f) + list(x_f[::-1]), y=list(f["high"]) + list(f["low"][::-1]), fill="toself",
                    fillcolor="rgba(47,107,58,0.15)", line=dict(width=0), name="Likely range", hoverinfo="skip")
    fig.add_scatter(x=x_f, y=f["forecast"], mode="lines+markers", name="Forecast", line=dict(color=ui.GREEN, width=3))
    fig.update_layout(height=360, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.1), yaxis_title="Units")
    st.plotly_chart(fig, use_container_width=True)
    row = fc_sum[fc_sum["product"] == plant].iloc[0]
    err = "–" if pd.isna(row["error_pct"]) else f"±{row['error_pct']:.0%}"
    st.caption(f"Method: **{row['method']}** · typical monthly error on recent months: {err}")

    st.markdown("**All plants**")
    st.dataframe(
        fc_sum.sort_values("next_3_months", ascending=False), hide_index=True, use_container_width=True,
        column_config={
            "product": "Plant", "method": "Method",
            "next_3_months": st.column_config.NumberColumn("Next 3 months", format="%.0f"),
            "last_3_months": st.column_config.NumberColumn("Last 3 months", format="%.0f"),
            "avg_month_last_year": st.column_config.NumberColumn("Avg month (12m)", format="%.0f"),
            "error_pct": st.column_config.NumberColumn("Typical error", format="percent"),
        },
    )

with tab_batches:
    st.caption("Plants that are sown or potted but not yet saleable. Neither Zoho nor Vyapar tracks these, "
               "so logging them here stops the plan from asking you to grow the same plants twice.")
    prods = pd.read_sql_query("SELECT id, name, grow_weeks FROM products WHERE active = 1 ORDER BY name", conn)
    default_grow = db.num_setting(conn, "default_grow_weeks")
    with st.form("add_batch", clear_on_submit=True):
        c = st.columns([3, 1, 1.4, 2])
        name = c[0].selectbox("Plant", prods["name"])
        qty = c[1].number_input("Quantity", min_value=1, step=10, value=100)
        started = c[2].date_input("Started on", value=dt.date.today())
        note = c[3].text_input("Note (optional)")
        if st.form_submit_button("Add batch"):
            row = prods[prods["name"] == name].iloc[0]
            weeks = row["grow_weeks"] if pd.notna(row["grow_weeks"]) else default_grow
            ready = started + dt.timedelta(weeks=float(weeks))
            conn.execute("INSERT INTO batches(product_id, qty, started_on, ready_on, note) VALUES (?,?,?,?,?)",
                         (int(row["id"]), qty, started.isoformat(), ready.isoformat(), note or None))
            conn.commit()
            ui.bump()
            st.success(f"Added {qty} × {name}, expected ready {ready:%d %b %Y}.")
            st.rerun()
    b = pd.read_sql_query(
        """SELECT b.id, p.name AS plant, b.qty, b.started_on, b.ready_on, b.note, b.status = 'done' AS done
           FROM batches b JOIN products p ON p.id = b.product_id WHERE b.status = 'growing' ORDER BY b.ready_on""",
        conn,
    )
    if b.empty:
        st.caption("No batches logged.")
    else:
        edited = st.data_editor(
            b, hide_index=True, use_container_width=True, disabled=["id", "plant", "started_on"],
            column_config={"id": None, "done": st.column_config.CheckboxColumn("Ready / sold into stock"),
                           "qty": st.column_config.NumberColumn("Quantity", min_value=0)},
            key="batches_editor",
        )
        if st.button("Save batch changes"):
            for r in edited.itertuples():
                conn.execute("UPDATE batches SET qty = ?, ready_on = ?, note = ?, status = ? WHERE id = ?",
                             (r.qty, str(r.ready_on), r.note, "done" if r.done else "growing", int(r.id)))
            conn.commit()
            ui.bump()
            st.rerun()
        st.caption("Tick a batch once its plants are ready: they'll show up in Zoho/Vyapar stock from then on.")
