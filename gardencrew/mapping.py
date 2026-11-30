"""One master product list, with each Zoho / Vyapar item linked to it.

Exact (normalised) name matches link automatically. Close-but-not-exact names
are linked to a best guess and queued for a person to confirm, because a wrong
merge silently corrupts every report. Different sizes ("6in" vs "8in") never merge.
"""
import io
import re

import pandas as pd
from rapidfuzz import fuzz

from .util import normalize

MERGE_SCORE = None  # never merge on a similar name alone: a person confirms every non-identical match
REVIEW_SCORE = 75  # >= this: keep separate, but ask whether they are the same plant


def _numbers(norm):
    return set(re.findall(r"\d+(?:\.\d+)?[a-z]*", norm))


def similarity(a_norm, b_norm):
    """0-100. Names whose sizes/numbers differ are treated as different plants."""
    na, nb = _numbers(a_norm), _numbers(b_norm)
    if na and nb and na != nb:
        return 0.0
    return max(fuzz.token_sort_ratio(a_norm, b_norm), fuzz.token_set_ratio(a_norm, b_norm) - 5)


def _get_or_create_product(conn, name):
    name = " ".join(str(name).split())
    row = conn.execute("SELECT id FROM products WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO products(name) VALUES (?)", (name,)).lastrowid


def refresh_links(conn):
    """Link every item seen in sales or stock that has no link yet. Zoho first: its names become master names."""
    pending = conn.execute(
        """
        SELECT source, item_key, MAX(item_name) AS item_name FROM (
            SELECT source, item_key, item_name FROM sales_lines
            WHERE NOT (source = 'zoho' AND item_key LIKE 'n:%')  -- typed lines with no Zoho item
            UNION ALL
            SELECT source, item_key, item_name FROM stock_levels
        ) t
        WHERE NOT EXISTS (SELECT 1 FROM item_links l WHERE l.source = t.source AND l.item_key = t.item_key)
        GROUP BY source, item_key
        ORDER BY CASE source WHEN 'zoho' THEN 0 ELSE 1 END, item_name
        """
    ).fetchall()
    if not pending:
        return 0

    # Known names -> product, and which sources each product already has.
    exact = {}
    for r in conn.execute("SELECT id, name FROM products"):
        exact.setdefault(normalize(r["name"]), r["id"])
    for r in conn.execute("SELECT item_name, product_id FROM item_links WHERE product_id IS NOT NULL"):
        exact.setdefault(normalize(r["item_name"]), r["product_id"])
    sources_of = {}
    for r in conn.execute("SELECT product_id, source FROM item_links WHERE product_id IS NOT NULL"):
        sources_of.setdefault(r["product_id"], set()).add(r["source"])
    names = {r["id"]: normalize(r["name"]) for r in conn.execute("SELECT id, name FROM products")}

    for p in pending:
        source, key, name = p["source"], p["item_key"], p["item_name"]
        norm = normalize(name)
        if norm in exact:
            pid, cand, score, status = exact[norm], None, 100.0, "auto"
        else:
            best_id, best = None, 0.0
            for pid_, pnorm in names.items():
                if source in sources_of.get(pid_, set()):
                    continue  # two items from the same system are different products
                s = similarity(norm, pnorm)
                if s > best:
                    best_id, best = pid_, s
            if MERGE_SCORE is not None and best >= MERGE_SCORE:
                pid, cand, score, status = best_id, best_id, best, "review"
            else:
                pid = _get_or_create_product(conn, name)
                names[pid] = norm
                if best >= REVIEW_SCORE:
                    cand, score, status = best_id, best, "review"
                else:
                    cand, score, status = None, None, "auto"
            exact[norm] = pid
        sources_of.setdefault(pid, set()).add(source)
        conn.execute(
            "INSERT INTO item_links(source, item_key, item_name, product_id, candidate_id, score, status) VALUES (?,?,?,?,?,?,?)",
            (source, key, name, pid, cand, score, status),
        )
    conn.commit()
    return len(pending)


def name_after_zoho(conn):
    """A product that contains a Zoho item is shown under that Zoho item's name (the master name everywhere else).
    After people join several names into one product, this stops it ending up named after a minor variant."""
    rows = conn.execute(
        """SELECT l.product_id, l.item_name, p.name AS current,
                  (SELECT COALESCE(SUM(ABS(s.amount)), 0) FROM sales_lines s
                    WHERE s.source = 'zoho' AND s.item_key = l.item_key) AS sold
           FROM item_links l JOIN products p ON p.id = l.product_id
           WHERE l.source = 'zoho' ORDER BY l.product_id, sold DESC"""
    ).fetchall()
    renamed, seen = 0, set()
    for r in rows:
        if r["product_id"] in seen:
            continue
        seen.add(r["product_id"])
        name = " ".join(str(r["item_name"]).split())
        if name == r["current"]:
            continue
        if conn.execute("SELECT 1 FROM products WHERE name = ? AND id != ?", (name, r["product_id"])).fetchone():
            continue  # another product already uses that name; leave it
        conn.execute("UPDATE products SET name = ? WHERE id = ?", (name, r["product_id"]))
        renamed += 1
    conn.commit()
    return renamed


def category_sources(conn):
    """Every category a system gives each product: product, source, item name, category."""
    from .zoho import ACCOUNT_CATEGORY

    rows = []
    for r in conn.execute(
        """SELECT l.product_id, p.name AS product, l.item_name, z.account FROM item_links l
           JOIN zoho_items z ON z.item_key = l.item_key JOIN products p ON p.id = l.product_id
           WHERE l.source = 'zoho' AND z.account IS NOT NULL"""
    ):
        rows.append((r["product_id"], r["product"], "zoho", r["item_name"], ACCOUNT_CATEGORY.get(r["account"], r["account"])))
    for r in conn.execute(
        """SELECT l.product_id, p.name AS product, l.item_name, c.category FROM item_links l
           JOIN item_categories c ON c.source = l.source AND c.item_key = l.item_key
           JOIN products p ON p.id = l.product_id WHERE l.product_id IS NOT NULL"""
    ):
        rows.append((r["product_id"], r["product"], "vyapar", r["item_name"], r["category"]))
    return pd.DataFrame(rows, columns=["product_id", "product", "source", "item_name", "category"])


def apply_categories(conn):
    """Give products without a category the one their systems give them (Zoho's sales account first,
    then Vyapar's category). Never overwrites a category already set, so edits in the app stay."""
    cs = category_sources(conn)
    if cs.empty:
        return 0
    cs["order"] = cs["source"].map({"zoho": 0, "vyapar": 1})
    first = cs.sort_values("order").drop_duplicates("product_id")
    n = 0
    for r in first.itertuples():
        n += conn.execute("UPDATE products SET category = ? WHERE id = ? AND (category IS NULL OR category = '')",
                          (r.category, int(r.product_id))).rowcount
    conn.commit()
    return n


def category_conflicts(conn):
    """Products whose Zoho and Vyapar items are in different categories (someone should decide)."""
    cs = category_sources(conn)
    if cs.empty:
        return cs
    many = cs.groupby("product_id")["category"].nunique()
    out = cs[cs["product_id"].isin(many[many > 1].index)]
    cur = dict(conn.execute("SELECT id, category FROM products").fetchall())
    return out.assign(current=out["product_id"].map(cur)).sort_values(["product", "source"])


def cleanup_orphans(conn):
    # A product about to be removed may still be someone's proposed match: clear that reference first.
    conn.execute(
        """UPDATE item_links SET candidate_id = NULL WHERE candidate_id IS NOT NULL
           AND candidate_id NOT IN (SELECT product_id FROM item_links WHERE product_id IS NOT NULL)
           AND candidate_id NOT IN (SELECT product_id FROM batches)"""
    )
    conn.execute(
        """DELETE FROM products WHERE id NOT IN (SELECT product_id FROM item_links WHERE product_id IS NOT NULL)
           AND id NOT IN (SELECT product_id FROM batches)"""
    )
    conn.commit()


def review_queue(conn, include_confirmed=False):
    where = "" if include_confirmed else "AND l.status = 'review'"
    return pd.read_sql_query(
        f"""
        SELECT l.source, l.item_key, l.item_name, c.name AS proposed_match, ROUND(l.score) AS score,
               CASE WHEN l.product_id = l.candidate_id THEN 1 ELSE 0 END AS same_plant, l.status
        FROM item_links l LEFT JOIN products c ON c.id = l.candidate_id
        WHERE l.candidate_id IS NOT NULL {where}
        ORDER BY l.score DESC
        """,
        conn,
    )


def decide(conn, source, item_key, same_plant):
    """A person confirmed (or rejected) the proposed match for one item."""
    link = conn.execute(
        "SELECT item_name, candidate_id FROM item_links WHERE source = ? AND item_key = ?", (source, item_key)
    ).fetchone()
    if link is None or link["candidate_id"] is None:
        return
    if same_plant:
        pid = link["candidate_id"]
    else:
        pid = _get_or_create_product(conn, link["item_name"])
        if pid == link["candidate_id"]:  # identical display names; keep them apart
            pid = _get_or_create_product(conn, f"{link['item_name']} ({source})")
    conn.execute(
        "UPDATE item_links SET product_id = ?, status = 'confirmed' WHERE source = ? AND item_key = ?",
        (pid, source, item_key),
    )
    conn.commit()
    cleanup_orphans(conn)


def relink(conn, source, item_key, product_id):
    conn.execute(
        "UPDATE item_links SET product_id = ?, status = 'confirmed' WHERE source = ? AND item_key = ?",
        (int(product_id), source, item_key),
    )
    conn.commit()
    cleanup_orphans(conn)


def all_links(conn):
    return pd.read_sql_query(
        """SELECT l.source, l.item_key, l.item_name, p.name AS product, l.status, ROUND(l.score) AS score
           FROM item_links l LEFT JOIN products p ON p.id = l.product_id ORDER BY p.name, l.source""",
        conn,
    )


REVIEW_COLUMNS = ["Source", "Item key", "Name in that system", "Proposed match", "Match score", "Same plant? (Y/N)"]


def export_review_excel(conn):
    """A sheet the client fills in: only the uncertain matches."""
    q = review_queue(conn)
    out = pd.DataFrame(
        {
            "Source": q["source"].str.title(),
            "Item key": q["item_key"],
            "Name in that system": q["item_name"],
            "Proposed match": q["proposed_match"],
            "Match score": q["score"],
            "Same plant? (Y/N)": "",
        }
    )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        out.to_excel(xl, index=False, sheet_name="Confirm matches")
        ws = xl.sheets["Confirm matches"]
        for col, width in zip("ABCDEF", [10, 22, 40, 40, 12, 18]):
            ws.column_dimensions[col].width = width
    return buf.getvalue()


def import_review_excel(conn, file):
    """Apply the client's Y/N answers. Returns (applied, skipped)."""
    # The matches may be on any sheet (the client checklist has several): use the one with the right columns.
    sheets = pd.read_excel(file, dtype=str, sheet_name=None)
    df = next((s for s in sheets.values() if all(c in s.columns for c in REVIEW_COLUMNS)), next(iter(sheets.values())))
    missing = [c for c in REVIEW_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"This isn't the matching sheet exported from the app (missing: {', '.join(missing)}).")
    applied = skipped = 0
    for _, r in df.iterrows():
        answer = str(r["Same plant? (Y/N)"] or "").strip().lower()
        if answer in ("y", "yes", "same"):
            decide(conn, str(r["Source"]).lower(), str(r["Item key"]), True)
            applied += 1
        elif answer in ("n", "no", "different"):
            decide(conn, str(r["Source"]).lower(), str(r["Item key"]), False)
            applied += 1
        else:
            skipped += 1
    return applied, skipped


def products_df(conn):
    return pd.read_sql_query(
        """SELECT p.id, p.name, p.category, p.grow_weeks, p.loss_pct, p.active,
                  GROUP_CONCAT(DISTINCT l.source) AS sources
           FROM products p LEFT JOIN item_links l ON l.product_id = p.id
           GROUP BY p.id ORDER BY p.name""",
        conn,
    )


def update_products(conn, df):
    """Save edits to category / grow time / loss % / active from the products editor."""
    for _, r in df.iterrows():
        def val(x):
            return None if x is None or (isinstance(x, float) and pd.isna(x)) or x == "" else x

        conn.execute(
            "UPDATE products SET category = ?, grow_weeks = ?, loss_pct = ?, active = ? WHERE id = ?",
            (val(r.get("category")), val(r.get("grow_weeks")), val(r.get("loss_pct")),
             1 if bool(r.get("active", True)) else 0, int(r["id"])),
        )
    conn.commit()
