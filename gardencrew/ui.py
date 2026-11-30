"""Shared Streamlit helpers: database connection, cached data, month picker, login."""
import hmac

import pandas as pd
import streamlit as st

from . import analytics as A
from . import config, db
from . import forecast as F

GREEN = "#3b773a"  # Garden Crew logo green
SOURCE_COLORS = {"zoho": "#3b773a", "vyapar": "#855b27"}  # logo green and brown


@st.cache_resource
def get_conn():
    return db.connect()


def version():
    return db.get_setting(get_conn(), "data_version", "0")


def bump():
    """Call after any write so cached numbers are recomputed."""
    conn = get_conn()
    db.set_setting(conn, "data_version", str(int(version()) + 1))


@st.cache_data(show_spinner=False)
def sales(_v):
    return A.load_sales(get_conn())


@st.cache_data(show_spinner="Forecasting each plant…")
def forecasts(_v):
    return F.forecast_all(sales(_v))


@st.cache_data(show_spinner=False)
def stock_health(_v):
    return A.stock_health(get_conn(), sales(_v))


@st.cache_data(show_spinner=False)
def plan(_v):
    fc_long, _ = forecasts(_v)
    return F.production_plan(get_conn(), sales(_v), fc_long)


def require_login():
    pw = config.app_password()
    if not pw or st.session_state.get("authed"):
        return
    st.title("🌿 Garden Crew Insights")
    with st.form("login"):
        entered = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in"):
            if hmac.compare_digest(entered, pw):
                st.session_state["authed"] = True
                st.rerun()
            st.error("Wrong password.")
    st.stop()


def has_data(df):
    if df.empty:
        st.info("No sales data yet. Go to **Data & sync** to connect Zoho and upload the Vyapar exports.")
        st.page_link("views/data.py", label="Open Data & sync", icon="🔄")
        st.stop()


def month_picker(df, key="month"):
    months = A.months_available(df)
    labels = [m.strftime("%B %Y") for m in months]
    default = 0
    end = A.data_end(df)
    if len(months) > 1 and end.day < end.days_in_month:
        default = 1  # current month is still running; default to the last full month
    if key in st.session_state and st.session_state[key] in labels:
        default = labels.index(st.session_state[key])
    choice = st.sidebar.selectbox("Month", labels, index=default, key=f"_{key}")
    st.session_state[key] = choice
    m = months[labels.index(choice)]
    if m == end.to_period("M") and end.day < end.days_in_month:
        st.sidebar.caption(f"⚠️ {choice} is still in progress (data up to {end:%d %b}).")
    return m


def warnings_banner():
    conn = get_conn()
    waiting = int(db.get_setting(conn, "zoho_docs_waiting", "0") or 0)
    if waiting:
        st.warning(f"Zoho history is still loading: {waiting:,} invoices will be fetched on the next syncs (Zoho's daily API limit). "
                   "Totals for older months may be incomplete until then.")
    n = conn.execute("SELECT COUNT(*) FROM item_links WHERE status = 'review'").fetchone()[0]
    if n:
        st.caption(f"🔗 {n} product names still need a Zoho↔Vyapar match confirmed. [Review them](/matching)")
    if db.get_setting(conn, "is_demo", "0") == "1":
        st.sidebar.warning("Demo data: not Garden Crew's real numbers.")


def fmt_table(df, money=(), ints=(), pcts=(), signed=(), dec1=()):
    cfg = {}
    for c in money:
        cfg[c] = st.column_config.NumberColumn(c, format="AED %,.0f")
    for c in ints:
        cfg[c] = st.column_config.NumberColumn(c, format="%,.0f")
    for c in dec1:
        cfg[c] = st.column_config.NumberColumn(c, format="%,.1f")
    for c in pcts:
        cfg[c] = st.column_config.NumberColumn(c, format="percent")
    for c in signed:
        cfg[c] = st.column_config.NumberColumn(c, format="percent")
    return cfg


def period_label(p):
    return p.strftime("%b %Y") if isinstance(p, pd.Period) else str(p)
