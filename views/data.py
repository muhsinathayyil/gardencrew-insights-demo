import pandas as pd
import streamlit as st
from dotenv import set_key

from gardencrew import config, db, importer, ui, zoho
from gardencrew.util import inr

conn = ui.get_conn()
st.title("Data & sync")

# ---------------- Zoho ----------------
st.header("Zoho Books", divider="green")
creds = config.zoho_credentials()
connected = bool(creds["refresh_token"] and creds["client_id"] and creds["client_secret"])
last = db.get_setting(conn, "zoho_last_sync", "")
if connected:
    st.success(f"Connected (organisation {creds['org_id'] or '— not set'}). Last sync: {last or 'never'}.")
else:
    st.info("Not connected yet. Follow the steps below (one time, ~10 minutes).")

with st.expander("Connect Zoho Books" if not connected else "Reconnect Zoho Books", expanded=not connected):
    st.markdown(
        f"""
1. Open **[api-console.zoho.com]({config.ZOHO_ACCOUNTS_URL.replace('accounts', 'api-console')})** signed in as the Zoho Books admin.
2. **Add Client → Self Client → Create**. Copy the **Client ID** and **Client Secret** below.
3. In the Self Client, open **Generate Code**, paste these scopes (read-only — the app can never change your books):
"""
    )
    st.code(config.ZOHO_SCOPES, language=None)
    st.markdown("4. Time duration: **10 minutes**, description: `Garden Crew Insights`, then **Create** and copy the code.\n"
                "5. Paste everything here within 10 minutes and press **Connect**. The keys are saved only in this "
                "computer's `.env` file.")
    with st.form("zoho_connect"):
        cid = st.text_input("Client ID", value=creds["client_id"])
        secret = st.text_input("Client Secret", type="password", placeholder="(saved)" if creds["client_secret"] else "")
        code = st.text_input("Generated code", type="password")
        org = st.text_input("Organisation ID", value=creds["org_id"] or "",
                            help="In Zoho Books: Settings → Organisation Profile. It's also the number in the "
                                 "address bar after /app/ (e.g. books.zoho.com/app/123456789).")
        if st.form_submit_button("Connect", type="primary"):
            secret = secret or creds["client_secret"]
            try:
                token = zoho.exchange_grant_code(code, {"client_id": cid.strip(), "client_secret": secret.strip()})
                config.ENV_PATH.touch(exist_ok=True)
                set_key(str(config.ENV_PATH), "ZOHO_CLIENT_ID", cid.strip())
                set_key(str(config.ENV_PATH), "ZOHO_CLIENT_SECRET", secret.strip())
                set_key(str(config.ENV_PATH), "ZOHO_REFRESH_TOKEN", token)
                if org.strip():
                    set_key(str(config.ENV_PATH), "ZOHO_ORG_ID", org.strip())
                client = zoho.ZohoClient()
                orgs = zoho.list_organizations(client)
                st.success("Connected. Organisations on this account: " +
                           ", ".join(f"{o['name']} ({o['organization_id']})" for o in orgs))
                if not org.strip() and len(orgs) == 1:
                    set_key(str(config.ENV_PATH), "ZOHO_ORG_ID", orgs[0]["organization_id"])
            except Exception as e:  # noqa: BLE001 - show any connection problem to the user
                st.error(str(e))

if connected:
    c = st.columns([1, 3])
    if c[0].button("🔄 Sync Zoho now", type="primary"):
        bar = st.progress(0.0, text="Starting…")
        try:
            stats = zoho.sync(conn, progress=lambda t, f: bar.progress(min(max(f, 0.0), 1.0), text=t))
            ui.bump()
            msg = (f"Done: {stats['docs_fetched']:,} invoices/credit notes updated, {stats['docs_removed']} removed, "
                   f"{stats['stock_items']} stock items, {stats['api_calls']} API calls.")
            st.success(msg)
            if stats["docs_waiting"]:
                st.warning(f"{stats['docs_waiting']:,} older documents are waiting because of Zoho's daily API limit. "
                           "They'll come in on the next syncs (the nightly sync does this automatically).")
            for w in stats["warnings"]:
                st.warning(w)
        except zoho.ZohoError as e:
            st.error(str(e))
    c[1].caption("The first sync pulls everything since "
                 f"{db.data_start(conn):%d %b %Y} and can take a while. After that, only changed "
                 "invoices are fetched. `sync_zoho.bat` does the same thing and can be scheduled nightly.")

# ---------------- Vyapar ----------------
st.header("Vyapar uploads", divider="orange")
st.markdown(
    "Vyapar has no API, so once a month export these reports to Excel and drop them here:\n"
    "- **Item Report By Party** for the month (one row per item). Keep Vyapar's file name, "
    "e.g. `ItemReportByParty_01_10_26_to_31_10_26.xlsx`: the app reads the month from it.\n"
    "- **Stock Summary** for all items, and once per category (Imported, Nursery, Trading) so each item gets "
    "its category.\n\n"
    "Uploading a period again **replaces** that period, so re-uploading never double counts."
)

kind_label = st.radio("What are you uploading?", ["Item-wise sales", "Stock summary"], horizontal=True)
kind = "sales" if kind_label == "Item-wise sales" else "stock"
up = st.file_uploader("Vyapar Excel or CSV export", type=["xlsx", "xls", "csv"], key=f"up_{kind}")
if up is not None:
    try:
        raw = importer.read_raw(up)
        table, mapping = importer.detect(raw, kind)
    except Exception as e:  # noqa: BLE001
        st.error(f"Couldn't read this file: {e}")
        st.stop()
    fields = importer.SALES_FIELDS if kind == "sales" else importer.STOCK_FIELDS
    period = None
    if kind == "sales" and not mapping.get("date"):
        # A period summary (Item Report By Party): one row per item, no dates.
        guess = importer.period_from_name(up.name)
        st.info("This file has no date column, so it's treated as a summary for one period"
                + (f". Period read from the file name: **{guess[0]:%d %b %Y} – {guess[1]:%d %b %Y}**." if guess
                   else ". The file name doesn't say which period, so choose it below."))
        pc = st.columns(2)
        p_from = pc[0].date_input("Period from", value=guess[0] if guess else None, format="DD/MM/YYYY")
        p_to = pc[1].date_input("Period to", value=guess[1] if guess else None, format="DD/MM/YYYY")
        if not p_from or not p_to or p_from > p_to:
            st.error("Choose the period this file covers.")
            st.stop()
        period = (p_from, p_to)
    with st.expander("Columns detected (fix here if one is wrong)",
                     expanded=bool(importer.missing_required(mapping, kind, period))):
        opts = ["—"] + list(table.columns)
        cols = st.columns(3)
        for i, f in enumerate(fields):
            cur = mapping.get(f)
            sel = cols[i % 3].selectbox(importer.FIELD_LABELS.get(f, f), opts,
                                        index=opts.index(cur) if cur in opts else 0, key=f"map_{kind}_{f}")
            mapping[f] = None if sel == "—" else sel
    missing = importer.missing_required(mapping, kind, period)
    if missing:
        st.error("Please choose the column for: " + ", ".join(importer.FIELD_LABELS.get(m, m) for m in missing))
        st.dataframe(table.head(10), use_container_width=True)
        st.stop()
    if kind == "sales":
        clean, notes = importer.parse_sales(table, mapping, period)
        clean, early_note = importer.apply_start(clean, db.data_start(conn))
        if early_note:
            notes.append(early_note)
        if clean.empty:
            st.error("No sales lines found. Check the column choices above.")
            st.stop()
        d_from = period[0].isoformat() if period else clean["date"].min()
        d_to = period[1].isoformat() if period else clean["date"].max()
        overlap = conn.execute("SELECT COUNT(*) FROM sales_lines WHERE source='vyapar' AND date BETWEEN ? AND ?",
                               (d_from, d_to)).fetchone()[0]
        c = st.columns(5)
        c[0].metric("Lines", f"{len(clean):,}")
        c[1].metric("Units", f"{clean['qty'].sum():,.0f}")
        c[2].metric("Total", inr(clean["amount"].sum()))
        c[3].metric("From", pd.to_datetime(d_from).strftime("%d %b %Y"))
        c[4].metric("To", pd.to_datetime(d_to).strftime("%d %b %Y"))
        st.caption("Check these against the Total row at the bottom of the Vyapar report.")
        for n in notes:
            st.caption("• " + n)
        st.dataframe(clean[["date", "doc_number", "customer", "item_name", "qty", "amount", "doc_type"]].head(15),
                     hide_index=True, use_container_width=True)
        to_save, save_period = clean, period
        rest = importer.remainder_after_loaded(conn, clean, period) if period else None
        if rest is not None:
            # e.g. a file for 1 Aug – 24 Nov when Aug, Sep and Oct are already loaded month by month
            only_new = st.checkbox(
                f"Keep the months already loaded and add only {rest[1][0]:%d %b} – {rest[1][1]:%d %b %Y} "
                "(recommended: keeps the month-by-month figures)", value=True)
            if only_new:
                to_save, save_period = rest[0], rest[1]
                st.info(f"Adds {len(to_save):,} lines, {to_save['qty'].sum():,.0f} units, {inr(to_save['amount'].sum())}.")
                for n in rest[2]:
                    st.caption("• " + n)
                overlap = 0
        if overlap:
            st.warning(f"This replaces {overlap:,} Vyapar lines already saved for these dates.")
        if st.button("Save these sales", type="primary"):
            res = importer.save_sales(conn, to_save, file_name=up.name, period=save_period,
                                      notes=rest[2] if (rest is not None and to_save is rest[0]) else None)
            ui.bump()
            st.success(f"Saved {res['rows']:,} lines ({res['from']} to {res['to']}).")
    else:
        clean = importer.parse_stock(table, mapping)
        c = st.columns(3)
        c[0].metric("Items", f"{len(clean):,}")
        c[1].metric("Units in stock", f"{clean['qty'].sum():,.0f}")
        c[2].metric("Stock value", inr(clean["value"].sum()))
        st.dataframe(clean.head(15), hide_index=True, use_container_width=True)
        sc = st.columns(2)
        as_of = sc[0].date_input("Stock is as of", value=importer.stock_date_from_name(up.name) or "today",
                                 format="DD/MM/YYYY", help="Read from the file name when Vyapar's name is kept.")
        opts_cat = ["All items (full stock summary)"] + importer.CATEGORIES
        guess_cat = importer.category_from_name(up.name)
        cat = sc[1].selectbox("This file contains", opts_cat, index=opts_cat.index(guess_cat) if guess_cat else 0,
                              help="Choose a category if the report was filtered to one category in Vyapar. "
                                   "Its items then get that category.")
        category = None if cat == opts_cat[0] else cat
        if st.button("Save stock levels", type="primary"):
            importer.save_stock(conn, clean, file_name=up.name, as_of=as_of.isoformat(), category=category)
            ui.bump()
            st.success(f"Saved stock for {len(clean):,} items" + (f" and set them as {category}." if category else "."))

# ---------------- History ----------------
st.header("What's loaded", divider="gray")
q = pd.read_sql_query(
    "SELECT source, COUNT(*) AS lines, MIN(date) AS first, MAX(date) AS last, SUM(amount) AS revenue FROM sales_lines GROUP BY source",
    conn,
)
st.dataframe(q, hide_index=True, column_config={"revenue": st.column_config.NumberColumn("Revenue", format="AED %.0f")})
hist = pd.read_sql_query(
    "SELECT created_at AS 'when', source, kind, file_name AS file, rows, date_from AS 'from', date_to AS 'to', note FROM imports ORDER BY id DESC LIMIT 30",
    conn,
)
st.dataframe(hist, hide_index=True, use_container_width=True)
