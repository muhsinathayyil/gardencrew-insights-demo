"""Import Vyapar Excel/CSV exports (Vyapar has no API).

Exports differ by version and often start with title rows, so the header row
and the columns are detected from their names. If detection gets a column
wrong, the app lets the person pick it, and the choice is passed back in here.

Re-importing a period replaces that period's Vyapar data, so uploading the same
month twice never double counts.
"""
import hashlib
import re

import pandas as pd

from .util import normalize, to_number

SALES_FIELDS = {
    "date": ["date", "invoice date", "txn date", "transaction date", "bill date", "sale date"],
    "doc_number": ["invoice no", "invoice number", "bill no", "bill number", "ref no", "txn no", "invoice", "order no", "number"],
    "customer": ["party name", "party", "customer name", "customer", "buyer"],
    "item_name": ["item name", "item", "product name", "product", "particulars", "item details", "description"],
    "item_code": ["item code", "sku", "product code", "code", "hsn sac"],
    "qty": ["quantity", "qty", "sale quantity", "sale qty", "sold qty", "units"],
    "rate": ["price unit", "rate", "price", "unit price", "sale price", "item price"],
    "amount": ["amount", "item amount", "total amount", "item total", "sale amount", "net amount", "total", "value"],
    "txn_type": ["transaction type", "txn type", "voucher type"],
}
SALES_REQUIRED = ["date", "item_name", "qty"]

STOCK_FIELDS = {
    "item_name": ["item name", "item", "product name", "product", "particulars"],
    "item_code": ["item code", "sku", "product code", "code"],
    "qty": ["stock qty", "stock quantity", "closing stock", "closing qty", "current stock", "quantity", "qty", "stock", "in stock"],
    "value": ["stock value", "closing value", "value", "amount", "total value"],
}
STOCK_REQUIRED = ["item_name", "qty"]

FIELD_LABELS = {
    "date": "Date", "doc_number": "Invoice no.", "customer": "Customer / party", "item_name": "Item name",
    "item_code": "Item code", "qty": "Quantity", "rate": "Rate", "amount": "Amount (before tax)",
    "txn_type": "Transaction type", "value": "Stock value",
}

RETURN_WORDS = ("return", "credit note", "cr note")
NON_SALE_WORDS = ("purchase", "payment", "expense", "estimate", "quotation", "order", "delivery challan",
                  "debit note", "opening", "adjust", "receipt", "loan")


CATEGORIES = ["Imported", "Nursery", "Trading"]


def _ddmmyy(d, m, y):
    import datetime as dt

    try:
        return dt.date(2000 + int(y), int(m), int(d))
    except ValueError:
        return None


def period_from_name(name):
    """Vyapar names exports by period, e.g. ItemReportByParty_01_10_26_to_31_10_26.xlsx -> (1 Oct 2026, 31 Oct 2026)."""
    m = re.search(r"(\d{2})_(\d{2})_(\d{2})_to_(\d{2})_(\d{2})_(\d{2})", str(name))
    if not m:
        return None
    a, b = _ddmmyy(*m.groups()[:3]), _ddmmyy(*m.groups()[3:])
    return (a, b) if a and b and a <= b else None


def stock_date_from_name(name):
    """StockSummaryReport_31_10_26.xlsx -> 31 Oct 2026."""
    m = re.search(r"StockSummaryReport_(\d{2})_(\d{2})_(\d{2})", str(name), re.I)
    return _ddmmyy(*m.groups()) if m else None


def category_from_name(name):
    """A guess shown as the default only (the person confirms it): a Vyapar stock summary filtered by category,
    saved as e.g. '..._31_10_26Nursery report.xlsx'. Returns None when the name doesn't say."""
    n = str(name).lower()
    hits = [c for c, words in (("Imported", ("import",)), ("Nursery", ("nursery",)), ("Trading", ("trading",))) if any(w in n for w in words)]
    return hits[0] if len(hits) == 1 else None


def _clean(h):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(h).lower()).split())


def read_raw(file, sheet=0):
    name = getattr(file, "name", str(file)).lower()
    if hasattr(file, "seek"):
        file.seek(0)
    if name.endswith(".csv"):
        return pd.read_csv(file, header=None, dtype=str, keep_default_na=False)
    return pd.read_excel(file, header=None, dtype=str, sheet_name=sheet).fillna("")


def _match_columns(headers, fields):
    cleaned = [_clean(h) for h in headers]
    found, used = {}, set()
    for pass_ in ("exact", "contains"):
        for field, names in fields.items():
            if field in found:
                continue
            for syn in names:
                hits = [
                    i for i, h in enumerate(cleaned)
                    if i not in used and h and (h == syn if pass_ == "exact" else re.search(rf"\b{re.escape(syn)}\b", h))
                ]
                if hits:
                    found[field] = headers[hits[0]]
                    used.add(hits[0])
                    break
    return found


def detect(raw, kind="sales"):
    """Find the header row and guess which column is which. Returns (table, mapping)."""
    fields = SALES_FIELDS if kind == "sales" else STOCK_FIELDS
    best_row, best_score = 0, -1
    for i in range(min(30, len(raw))):
        headers = [str(x) for x in raw.iloc[i].tolist()]
        score = len(_match_columns(headers, fields))
        if score > best_score:
            best_row, best_score = i, score
    headers = []
    for j, h in enumerate(raw.iloc[best_row].tolist()):
        h = str(h).strip() or f"Column {j + 1}"
        while h in headers:
            h += " "
        headers.append(h)
    table = raw.iloc[best_row + 1:].copy()
    table.columns = headers
    table = table[(table != "").any(axis=1)].reset_index(drop=True)
    return table, _match_columns(headers, fields)


def missing_required(mapping, kind="sales", period=None):
    req = SALES_REQUIRED if kind == "sales" else STOCK_REQUIRED
    if period:  # a period summary (e.g. Item Report By Party for one month) has no date column
        req = [f for f in req if f != "date"]
    missing = [f for f in req if not mapping.get(f)]
    if kind == "sales" and not mapping.get("amount") and not mapping.get("rate"):
        missing.append("amount")
    return missing


def _item_key(name, code):
    code = str(code or "").strip()
    return f"c:{code.lower()}" if code else "n:" + normalize(name)


def parse_sales(table, mapping, period=None):
    """Clean rows ready to store, plus a list of human-readable notes about what was skipped.

    period=(from, to) is for a period summary with one row per item and no dates (Vyapar's Item Report By
    Party): every row is dated on the period's first day, so it lands in that month."""
    col = lambda f: table[mapping[f]] if mapping.get(f) in table.columns else pd.Series([""] * len(table))  # noqa: E731
    raw_date = col("date").astype(str).str.strip()
    if period and not mapping.get("date"):
        raw_date = pd.Series([period[0].isoformat()] * len(table), index=table.index)
    df = pd.DataFrame(
        {
            "raw_date": raw_date,
            "doc_number": col("doc_number").astype(str).str.strip(),
            "customer": col("customer").astype(str).str.strip(),
            "item_name": col("item_name").astype(str).str.strip(),
            "item_code": col("item_code").astype(str).str.strip(),
            "qty": to_number(col("qty")),
            "rate": to_number(col("rate")),
            "amount": to_number(col("amount")),
            "txn_type": col("txn_type").astype(str).str.strip().str.lower(),
        }
    )
    notes = []
    n0 = len(df)
    # Vyapar uses day-first dates (23/11/2026). Excel dates arrive as ISO timestamps.
    iso = df["raw_date"].str.match(r"^\d{4}-\d{2}-\d{2}")
    dates = pd.Series(pd.NaT, index=df.index)
    dates[iso] = pd.to_datetime(df.loc[iso, "raw_date"].str[:10], errors="coerce", format="%Y-%m-%d")
    dates[~iso] = pd.to_datetime(df.loc[~iso, "raw_date"], errors="coerce", dayfirst=True, format="mixed")
    df["date"] = dates
    bad = df["date"].isna() | (df["item_name"] == "") | df["item_name"].str.lower().isin(["total", "grand total"])
    if bad.sum():
        notes.append(f"Skipped {int(bad.sum())} rows without a date or item (totals, blank or header rows).")
    df = df[~bad].copy()

    if mapping.get("txn_type"):
        t = df["txn_type"]
        other = t.apply(lambda s: s != "" and not any(w in s for w in RETURN_WORDS) and any(w in s for w in NON_SALE_WORDS))
        if other.sum():
            notes.append(f"Skipped {int(other.sum())} rows that aren't sales ({', '.join(sorted(t[other].unique())[:5])}).")
        df = df[~other].copy()
        is_return = df["txn_type"].apply(lambda s: any(w in s for w in RETURN_WORDS))
    else:
        is_return = pd.Series(False, index=df.index)

    df["qty"] = df["qty"].fillna(0)
    df["amount"] = df["amount"].where(df["amount"].notna(), df["qty"] * df["rate"]).fillna(0)
    if mapping.get("txn_type"):
        # The transaction type says which rows are returns; exports differ in whether they also show a minus.
        sign = is_return.map({True: -1, False: 1})
        df["qty"] = df["qty"].abs() * sign
        df["amount"] = df["amount"].abs() * sign
    else:
        # No transaction type (e.g. Item Report By Party): a negative row is a net return; keep its sign.
        is_return = (df["qty"] < 0) | (df["amount"] < 0)
    df["doc_type"] = is_return.map({True: "return", False: "sale"})
    if is_return.sum():
        notes.append(f"{int(is_return.sum())} return rows counted as negative sales.")
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    df["item_key"] = [_item_key(n, c) for n, c in zip(df["item_name"], df["item_code"])]
    notes.insert(0, f"{len(df)} of {n0} rows are sales lines.")
    return df.reset_index(drop=True), notes


def parse_stock(table, mapping):
    col = lambda f: table[mapping[f]] if mapping.get(f) in table.columns else pd.Series([""] * len(table))  # noqa: E731
    df = pd.DataFrame(
        {
            "item_name": col("item_name").astype(str).str.strip(),
            "item_code": col("item_code").astype(str).str.strip(),
            "qty": to_number(col("qty")),
            "value": to_number(col("value")),
        }
    )
    bad = (df["item_name"] == "") | df["qty"].isna() | df["item_name"].str.lower().isin(["total", "grand total"])
    df = df[~bad].copy()
    # Vyapar shows value 0 when an item has no purchase price: that's "cost not recorded", not "worth nothing".
    df.loc[(df["value"] == 0) & (df["qty"] > 0), "value"] = float("nan")
    df["item_key"] = [_item_key(n, c) for n, c in zip(df["item_name"], df["item_code"])]
    df = df.groupby(["item_key"], as_index=False).agg(item_name=("item_name", "first"), qty=("qty", "sum"),
                                                      value=("value", lambda v: v.sum(min_count=1)))
    return df


def apply_start(df, start):
    """Keep rows on/after the data start date. Returns (df, note or None)."""
    start = str(start)
    early = df["date"] < start
    if not early.any():
        return df, None
    note = f"Ignored {int(early.sum())} lines before {start} (data start date, see Plants & settings)."
    return df[~early].reset_index(drop=True), note


def loaded_through(conn, period, source="vyapar"):
    """Last day already covered by earlier uploads inside `period`, if those uploads start at the period start."""
    import datetime as dt

    rows = conn.execute(
        "SELECT date_from, date_to FROM imports WHERE source = ? AND kind = 'sales' AND date_from >= ? AND date_to <= ? "
        "ORDER BY date_from", (source, period[0].isoformat(), period[1].isoformat())).fetchall()
    covered = period[0] - dt.timedelta(days=1)
    for r in rows:  # follow uploads that join up day after day from the period start
        f, t = dt.date.fromisoformat(r["date_from"]), dt.date.fromisoformat(r["date_to"])
        if f <= covered + dt.timedelta(days=1):
            covered = max(covered, t)
    return covered if covered >= period[0] else None


def remainder_after_loaded(conn, df, period, source="vyapar"):
    """A summary covering a longer period than what's loaded (e.g. 1 Aug – 24 Nov when Aug–Oct are loaded):
    subtract what's already loaded and return only the rest, as a summary for the remaining days.
    Returns (rest_df, (new_from, period_end), notes) or None when nothing inside the period is loaded yet."""
    import datetime as dt

    upto = loaded_through(conn, period, source)
    if upto is None or upto >= period[1]:
        return None
    loaded = pd.read_sql_query(
        "SELECT item_key, MAX(item_name) AS item_name, SUM(qty) AS qty, SUM(amount) AS amount FROM sales_lines "
        "WHERE source = ? AND date BETWEEN ? AND ? GROUP BY item_key",
        conn, params=(source, period[0].isoformat(), upto.isoformat())).set_index("item_key")
    full = df.groupby("item_key").agg(item_name=("item_name", "first"), qty=("qty", "sum"), amount=("amount", "sum"))
    j = full.join(loaded, rsuffix="_loaded", how="outer")
    j["item_name"] = j["item_name"].fillna(j["item_name_loaded"])
    j[["qty", "amount", "qty_loaded", "amount_loaded"]] = j[["qty", "amount", "qty_loaded", "amount_loaded"]].fillna(0)
    j["qty"] = j["qty"] - j["qty_loaded"]
    j["amount"] = (j["amount"] - j["amount_loaded"]).round(2)
    j = j[(j["qty"].abs() > 1e-9) | (j["amount"].abs() > 0.005)]
    new_from = upto + dt.timedelta(days=1)
    notes = [f"{period[0]:%d %b} – {upto:%d %b %Y} is already loaded, so only {new_from:%d %b} – {period[1]:%d %b %Y} "
             "is added (this file minus what's loaded)."]
    for r in j[(j["qty"] < 0) | (j["amount"] < -0.05)].itertuples():  # ignore 1-fils rounding
        notes.append(f"Correction: {r.item_name}: Vyapar now shows {abs(r.qty):g} fewer units (AED {abs(r.amount):,.2f}) for the "
                     "loaded months than the earlier uploads (an invoice was probably edited or deleted, or it's a "
                     "return). The difference is counted in the new period so the overall total matches Vyapar.")
    rest = pd.DataFrame({
        "date": new_from.isoformat(), "doc_number": "", "customer": "", "item_name": j["item_name"],
        "item_code": "", "qty": j["qty"], "rate": float("nan"), "amount": j["amount"],
        "txn_type": "", "doc_type": ["return" if q < 0 or a < 0 else "sale" for q, a in zip(j["qty"], j["amount"])],
        "item_key": j.index,
    }).reset_index(drop=True)
    return rest, (new_from, period[1]), notes


def save_sales(conn, df, source="vyapar", file_name=None, period=None, notes=None):
    """Replace this source's lines inside the file's date range (or its stated period) with the file's lines.
    `notes` (e.g. corrections found while loading) are kept with the upload and shown in reports."""
    from . import db

    df, _ = apply_start(df, db.data_start(conn))
    if df.empty:
        raise ValueError("No sales lines found in this file.")
    if period:
        d_from, d_to = period[0].isoformat(), period[1].isoformat()
    else:
        d_from, d_to = df["date"].min(), df["date"].max()
    cur = conn.execute(
        "INSERT INTO imports(source, kind, file_name, rows, date_from, date_to) VALUES (?, 'sales', ?, ?, ?, ?)",
        (source, file_name, len(df), d_from, d_to),
    )
    import_id = cur.lastrowid
    removed = conn.execute(
        "DELETE FROM sales_lines WHERE source = ? AND date BETWEEN ? AND ?", (source, d_from, d_to)
    ).rowcount
    seen = {}
    rows = []
    for r in df.itertuples(index=False):
        base = f"{r.date}|{r.doc_number}|{r.item_key}|{r.qty}|{r.amount}"
        seen[base] = seen.get(base, 0) + 1
        rows.append(
            (source, hashlib.sha1(f"{base}|{seen[base]}".encode()).hexdigest(), r.doc_number or None,
             r.doc_number or None, r.doc_type, r.date, r.customer or None, r.item_key, r.item_name,
             float(r.qty), None if pd.isna(r.rate) else float(r.rate), float(r.amount), import_id)
        )
    conn.executemany(
        """INSERT INTO sales_lines(source, line_key, doc_id, doc_number, doc_type, date, customer, item_key, item_name, qty, rate, amount, import_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        rows,
    )
    note = " || ".join([f"replaced {removed} earlier lines in this period"] + list(notes or []))
    conn.execute("UPDATE imports SET note = ? WHERE id = ?", (note, import_id))
    conn.commit()
    from .mapping import refresh_links

    refresh_links(conn)
    return {"rows": len(rows), "replaced": removed, "from": d_from, "to": d_to}


def save_stock(conn, df, source="vyapar", file_name=None, as_of=None, category=None):
    """Save a stock summary. A full summary replaces all of this source's stock.
    A summary filtered to one category (category=...) also records that category for each of its items,
    and only updates those items' stock."""
    import datetime as dt

    as_of = as_of or dt.date.today().isoformat()
    if not category:
        conn.execute("DELETE FROM stock_levels WHERE source = ?", (source,))
    conn.executemany(
        "INSERT OR REPLACE INTO stock_levels(source, item_key, item_name, qty, value, as_of) VALUES (?,?,?,?,?,?)",
        [(source, r.item_key, r.item_name, float(r.qty), None if pd.isna(r.value) else float(r.value), as_of)
         for r in df.itertuples(index=False)],
    )
    if category:
        conn.executemany(
            "INSERT OR REPLACE INTO item_categories(source, item_key, item_name, category, as_of) VALUES (?,?,?,?,?)",
            [(source, r.item_key, r.item_name, category, as_of) for r in df.itertuples(index=False)],
        )
    conn.execute(
        "INSERT INTO imports(source, kind, file_name, rows, date_to, note) VALUES (?, 'stock', ?, ?, ?, ?)",
        (source, file_name, len(df), as_of, f"category: {category}" if category else "all categories"),
    )
    conn.commit()
    from .mapping import apply_categories, refresh_links

    refresh_links(conn)
    apply_categories(conn)
    return {"rows": len(df)}
