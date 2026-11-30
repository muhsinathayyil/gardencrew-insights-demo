import pandas as pd
import streamlit as st

from gardencrew import mapping, ui

conn = ui.get_conn()
st.title("Product matching")
st.markdown(
    "Zoho and Vyapar often name the same plant differently (*Peace Lily 5in* vs *Peace Lilly 5 in*). "
    "Exact matches are linked automatically. Close matches are listed here for a person to confirm. "
    "Different sizes are never merged."
)

q = mapping.review_queue(conn)
tab_review, tab_all = st.tabs([f"To confirm ({len(q)})", "All links"])

with tab_review:
    if q.empty:
        st.success("Nothing to confirm. Every product is matched.")
    else:
        st.caption("Tick **Same plant** where the two names are the same product, untick where they're different, then save. "
                   "Until confirmed, ticked rows are already counted together in the reports.")
        view = q.assign(same_plant=q["same_plant"].astype(bool))[["source", "item_name", "proposed_match", "score", "same_plant", "item_key"]]
        edited = st.data_editor(
            view, hide_index=True, use_container_width=True, disabled=["source", "item_name", "proposed_match", "score"],
            column_config={
                "source": "System", "item_name": "Name in that system", "proposed_match": "Looks like",
                "score": st.column_config.NumberColumn("Similarity", format="%d"),
                "same_plant": st.column_config.CheckboxColumn("Same plant"), "item_key": None,
            },
            key="review_editor",
        )
        if st.button("Save decisions", type="primary"):
            for r in edited.itertuples():
                mapping.decide(conn, r.source, r.item_key, bool(r.same_plant))
            ui.bump()
            st.success(f"Saved {len(edited)} decisions.")
            st.rerun()

    st.divider()
    st.markdown("**Ask the client to confirm instead**")
    st.caption("Download the list, send it to Garden Crew, they fill in Y or N, and you upload it back.")
    c = st.columns(2)
    c[0].download_button("⬇️ Download matching sheet", mapping.export_review_excel(conn), "GardenCrew_confirm_matches.xlsx",
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", disabled=q.empty)
    back = c[1].file_uploader("Upload the filled-in sheet", type=["xlsx"], label_visibility="collapsed")
    if back is not None and st.button("Apply answers"):
        try:
            applied, skipped = mapping.import_review_excel(conn, back)
            ui.bump()
            st.success(f"Applied {applied} answers ({skipped} rows left blank).")
        except ValueError as e:
            st.error(str(e))

with tab_all:
    links = mapping.all_links(conn)
    st.dataframe(links.drop(columns=["item_key"]), hide_index=True, use_container_width=True, height=420,
                 column_config={"source": "System", "item_name": "Name in that system", "product": "Master product",
                                "status": "How linked", "score": st.column_config.NumberColumn("Similarity", format="%d")})
    with st.expander("Move one item to a different product"):
        prods = pd.read_sql_query("SELECT id, name FROM products ORDER BY name", conn)
        labels = [f"{r.source.title()}: {r.item_name}" for r in links.itertuples()]
        i = st.selectbox("Item", range(len(labels)), format_func=lambda k: labels[k]) if labels else None
        target = st.selectbox("Should count as", prods["name"])
        if i is not None and st.button("Move"):
            r = links.iloc[i]
            mapping.relink(conn, r["source"], r["item_key"], int(prods.loc[prods["name"] == target, "id"].iloc[0]))
            ui.bump()
            st.success(f"{r['item_name']} now counts as {target}.")
            st.rerun()
