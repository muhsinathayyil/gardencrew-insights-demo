"""Sales analysis for any date range, on screen and as an Excel workbook.

Follows the layout of Garden Crew's own monthly analysis (Master Data, Summary with key answers, category and
price-band tables, Top Items, slow movers) and adds a month-by-month view. Every figure is calculated from the
synced Zoho data and the uploaded Vyapar files; nothing is estimated.
"""
import io

import pandas as pd

from . import analytics as A
from . import db
from .util import inr

PRICE_BANDS = [(0, 10, "Under AED 10"), (10, 50, "AED 10–50"), (50, 200, "AED 50–200"), (200, float("inf"), "AED 200+")]
SLOW_UNITS = 5


def price_band(p):
    if pd.isna(p):
        return "No price"
    for lo, hi, name in PRICE_BANDS:
        if lo <= p < hi:
            return name
    return PRICE_BANDS[-1][2]


def vyapar_periods(conn):
    return pd.read_sql_query(
        "SELECT date_from, date_to FROM imports WHERE source = 'vyapar' AND kind = 'sales' ORDER BY date_from", conn,
        parse_dates=["date_from", "date_to"])


def build(conn, start, end, df=None):
    """All tables for start..end (inclusive). Returns a dict, or None when there are no sales in the range."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    df = A.load_sales(conn) if df is None else df
    d = df[(df["date"] >= start) & (df["date"] <= end)].copy()
    if d.empty:
        return None
    vat_mode = db.get_setting(conn, "zoho_amounts")

    # ---- master data: one row per product ----
    names = (d.groupby(["product", "source"])["item_name"].agg(lambda s: " / ".join(sorted(set(s))))
             .unstack(fill_value=""))
    g = d.groupby(["product", "category"], dropna=False).agg(units=("qty", "sum"), sales=("amount", "sum")).reset_index()
    g = g.sort_values("sales", ascending=False).reset_index(drop=True)
    total, units = g["sales"].sum(), g["units"].sum()
    g["avg_price"] = (g["sales"] / g["units"]).where(g["units"] > 0)
    g["share"] = g["sales"] / total if total else 0.0
    g["cum_share"] = g["share"].cumsum()
    g["band"] = g["avg_price"].map(price_band)
    g["zoho_names"] = g["product"].map(names["zoho"]) if "zoho" in names else ""
    g["vyapar_names"] = g["product"].map(names["vyapar"]) if "vyapar" in names else ""
    g.insert(0, "rank", range(1, len(g) + 1))
    items_80 = int((g["cum_share"] < 0.8).sum() + 1)

    # ---- by month and system ----
    months = d.groupby(["month", "source"])["amount"].sum().unstack(fill_value=0.0)
    for s in ("zoho", "vyapar"):
        if s not in months:
            months[s] = 0.0
    months = months[["zoho", "vyapar"]]
    months["total"] = months.sum(axis=1)
    months["units"] = d.groupby("month")["qty"].sum()
    month_label = {m: m.strftime("%b %Y") + (f" (to {end:%d %b})" if m == end.to_period("M") and end.day < end.days_in_month
                                               else f" (from {start:%d %b})" if m == start.to_period("M") and start.day > 1 else "")
                   for m in months.index}

    # ---- category and price band ----
    def table(col):
        t = g.groupby(col).agg(sales=("sales", "sum"), units=("units", "sum"), items=("product", "count")).reset_index()
        t["share_sales"] = t["sales"] / total if total else 0.0
        t["share_units"] = t["units"] / units if units else 0.0
        t["avg_price"] = (t["sales"] / t["units"]).where(t["units"] > 0)
        return t.sort_values("sales", ascending=False).reset_index(drop=True)

    cat = table("category")
    band = table("band")
    band["order"] = band["band"].map({b[2]: i for i, b in enumerate(PRICE_BANDS)}).fillna(99)
    band = band.sort_values("order").drop(columns="order").reset_index(drop=True)
    cat_month = d.pivot_table(index="category", columns="month", values="amount", aggfunc="sum", fill_value=0.0)

    # ---- top lists ----
    cols = ["product", "category", "units", "sales", "share"]
    top_value = g.head(10)[cols].reset_index(drop=True)
    top_units = g.sort_values("units", ascending=False).head(10)[cols].reset_index(drop=True)
    top_by_cat = {c: g[g["category"] == c].head(10)[cols].reset_index(drop=True) for c in cat["category"]}
    slow = g[g["units"] <= SLOW_UNITS].sort_values(["units", "sales"])[cols].reset_index(drop=True)

    # ---- key answers (plain sentences, all from the tables above) ----
    best, most = g.iloc[0], g.sort_values("units", ascending=False).iloc[0]
    money_cat, volume_cat = cat.iloc[0], cat.sort_values("units", ascending=False).iloc[0]
    hi = band[band["band"].isin(["AED 50–200", "AED 200+"])]
    answers = [
        ("What earned the most?", f"{best['product']} – {inr(best['sales'])} from {best['units']:,.0f} units"),
        ("What sold the most units?", f"{most['product']} – {most['units']:,.0f} units"),
        ("Which category earns the money?",
         f"{money_cat['category']} – {money_cat['share_sales']:.0%} of sales from {money_cat['share_units']:.0%} of units"),
        ("Which category moves the volume?",
         f"{volume_cat['category']} – {volume_cat['share_units']:.0%} of units at {inr(volume_cat['avg_price'])} per unit on average"),
        ("Where does the money come from?",
         f"Items priced AED 50+ are {hi['share_units'].sum():.0%} of units but {hi['share_sales'].sum():.0%} of sales"),
        ("How concentrated are sales?", f"The top {items_80} of {len(g)} items bring in 80% of sales"),
        ("What barely moved?", f"{len(slow)} items sold {SLOW_UNITS} units or fewer (see Top Items)"),
    ]
    if len(months) > 1:
        full = months[[not month_label[m].endswith(")") for m in months.index]]
        if len(full):
            bm = full["total"].idxmax()
            answers.append(("Best full month?", f"{bm.strftime('%B %Y')} – {inr(full.loc[bm, 'total'])}"))

    # ---- data notes ----
    vp = vyapar_periods(conn)
    notes = [
        f"Period: {start:%d %b %Y} – {end:%d %b %Y}. Zoho invoices and credit notes, plus Vyapar item reports for the same period.",
        ("Zoho amounts include VAT, as invoiced; Vyapar amounts have no VAT (as recorded in Vyapar). "
         f"Before VAT the total is {inr(d['amount_before_vat'].sum())}.") if vat_mode == "with_vat"
        else "All amounts are before VAT.",
        "Delivery charges and typed contract lines without an item (landscaping and maintenance work) are not included.",
        "Returns (Zoho credit notes, negative Vyapar rows) are taken off the sales.",
        "Plants with different names in Zoho and Vyapar are combined as confirmed by Garden Crew; "
        "the names used are in the Master Data sheet.",
    ]
    in_range = vp[(vp["date_to"] >= start) & (vp["date_from"] <= end)]
    cut = in_range[(in_range["date_from"] < start) | (in_range["date_to"] > end)]
    if not cut.empty:
        notes.append("Vyapar figures come as one total per uploaded period, so a Vyapar period that is only partly "
                     "inside the selected dates is counted in full: " +
                     ", ".join(f"{r.date_from:%d %b}–{r.date_to:%d %b}" for r in cut.itertuples()) + ".")
    # Corrections recorded when a Vyapar file was loaded (e.g. an invoice changed after an earlier upload)
    for (note,) in conn.execute(
            "SELECT note FROM imports WHERE source = 'vyapar' AND kind = 'sales' AND note LIKE '%Correction:%' "
            "AND date_to >= ? AND date_from <= ?", (start.date().isoformat(), end.date().isoformat())):
        notes += [p.strip() for p in note.split("||") if p.strip().startswith("Correction:")]
    last_v = vp["date_to"].max() if not vp.empty else None
    if last_v is not None and last_v < end:
        notes.append(f"Vyapar is loaded up to {last_v:%d %b %Y}; Vyapar sales after that aren't included yet.")
    last_z = df.loc[df["source"] == "zoho", "date"].max()
    if pd.notna(last_z) and last_z < end:
        notes.append(f"Zoho is synced up to {last_z:%d %b %Y}.")

    return {
        "start": start, "end": end, "total": total, "units": units, "items": len(g), "items_80": items_80,
        "by_source": d.groupby("source")["amount"].sum().to_dict(), "before_vat": d["amount_before_vat"].sum(),
        "master": g, "months": months, "month_label": month_label, "cat": cat, "band": band, "cat_month": cat_month,
        "top_value": top_value, "top_units": top_units, "top_by_cat": top_by_cat, "slow": slow,
        "answers": answers, "notes": notes,
    }


# ------------------------------------------------------------------ Excel
def to_excel(rep):
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from . import config

    GREEN, BROWN = "3B773A", "855B27"
    head_fill = PatternFill("solid", fgColor="E8F0E6")
    title_font, h_font, bold = Font(bold=True, size=16, color=GREEN), Font(bold=True, size=12, color=GREEN), Font(bold=True)
    money, pct_fmt, int_fmt = '#,##0.00', '0.0%', '#,##0'
    period = f"{rep['start']:%d %b %Y} – {rep['end']:%d %b %Y}"

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        wb = xl.book

        def header(ws, row, labels, col=1):
            for j, lab in enumerate(labels):
                c = ws.cell(row, col + j, lab)
                c.font, c.fill = bold, head_fill
                c.alignment = Alignment(wrap_text=True, vertical="center")

        def write_rows(ws, row, rows, formats, col=1):
            for i, r in enumerate(rows):
                for j, v in enumerate(r):
                    c = ws.cell(row + i, col + j, None if (isinstance(v, float) and pd.isna(v)) else v)
                    if formats[j]:
                        c.number_format = formats[j]
            return row + len(rows)

        def widths(ws, w):
            for j, x in enumerate(w, start=1):
                ws.column_dimensions[get_column_letter(j)].width = x

        # ---------------- Summary ----------------
        ws = wb.create_sheet("Summary")
        if config.LOGO_FLAT.exists():
            from openpyxl.drawing.image import Image as XlImage
            logo = XlImage(str(config.LOGO_FLAT))
            logo.width, logo.height = 130, 115
            ws.add_image(logo, "H1")
        ws["A1"], ws["A1"].font = f"Garden Crew – Sales analysis {period}", title_font
        ws["A2"] = "All figures calculated from Zoho Books and Vyapar. See Data notes at the bottom."
        r = 4
        ws.cell(r, 1, "Headline figures").font = h_font
        r = write_rows(ws, r + 1, [
            ("Total sales (AED)", rep["total"]),
            ("Zoho (AED)", rep["by_source"].get("zoho", 0.0)),
            ("Vyapar (AED)", rep["by_source"].get("vyapar", 0.0)),
            ("Total before VAT (AED)", rep["before_vat"]),
            ("Units sold", rep["units"]),
            ("Items sold", rep["items"]),
            ("Average price per unit (AED)", rep["total"] / rep["units"] if rep["units"] else None),
            ("Items that make 80% of sales", rep["items_80"]),
        ], [None, money]) + 1
        ws.cell(r, 1, "Key answers").font = h_font
        r = write_rows(ws, r + 1, rep["answers"], [None, None]) + 1

        ws.cell(r, 1, "By month").font = h_font
        header(ws, r + 1, ["Month", "Zoho (AED)", "Vyapar (AED)", "Total (AED)", "Units"])
        m = rep["months"]
        m_start = r + 2
        r = write_rows(ws, m_start, [(rep["month_label"][k], v.zoho, v.vyapar, v.total, v.units) for k, v in m.iterrows()],
                       [None, money, money, money, int_fmt])
        m_end = r - 1
        r += 1

        ws.cell(r, 1, "By category").font = h_font
        header(ws, r + 1, ["Category", "Sales (AED)", "Share of sales", "Share of units", "Units", "Avg price (AED)", "Items"])
        c = rep["cat"]
        c_start = r + 2
        r = write_rows(ws, c_start, [(x.category, x.sales, x.share_sales, x.share_units, x.units, x.avg_price, x.items)
                                     for x in c.itertuples()] + [("Total", rep["total"], 1, 1, rep["units"],
                                                                  rep["total"] / rep["units"], rep["items"])],
                       [None, money, pct_fmt, pct_fmt, int_fmt, money, int_fmt])
        c_end = r - 2
        r += 1

        ws.cell(r, 1, "By price per unit").font = h_font
        header(ws, r + 1, ["Price band", "Sales (AED)", "Share of sales", "Share of units", "Units", "Items"])
        b = rep["band"]
        r = write_rows(ws, r + 2, [(x.band, x.sales, x.share_sales, x.share_units, x.units, x.items) for x in b.itertuples()],
                       [None, money, pct_fmt, pct_fmt, int_fmt, int_fmt]) + 1

        ws.cell(r, 1, "Category by month (AED)").font = h_font
        cm = rep["cat_month"]
        header(ws, r + 1, ["Category"] + [rep["month_label"].get(k, k.strftime("%b %Y")) for k in cm.columns])
        r = write_rows(ws, r + 2, [[k] + list(v) for k, v in cm.iterrows()], [None] + [money] * len(cm.columns)) + 1

        ws.cell(r, 1, "Data notes").font = h_font
        for i, n in enumerate(rep["notes"]):
            ws.cell(r + 1 + i, 1, "• " + n)
        widths(ws, [34, 60, 16, 16, 12, 16, 10])
        for row in ws.iter_rows(min_row=5, max_col=2):
            row[1].alignment = Alignment(wrap_text=True, vertical="top")

        ch = BarChart(); ch.type = "col"; ch.grouping = "stacked"; ch.overlap = 100
        ch.title = "Sales by month (AED)"; ch.height, ch.width = 8, 16
        ch.add_data(Reference(ws, min_col=2, max_col=3, min_row=m_start - 1, max_row=m_end), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=m_start, max_row=m_end))
        ch.series[0].graphicalProperties.solidFill = GREEN
        ch.series[1].graphicalProperties.solidFill = BROWN
        ws.add_chart(ch, "I8")
        ch2 = BarChart(); ch2.type = "col"; ch2.title = "Share of sales vs share of units"; ch2.height, ch2.width = 8, 16
        ch2.add_data(Reference(ws, min_col=3, max_col=4, min_row=c_start - 1, max_row=c_end), titles_from_data=True)
        ch2.set_categories(Reference(ws, min_col=1, min_row=c_start, max_row=c_end))
        ch2.series[0].graphicalProperties.solidFill = GREEN
        ch2.series[1].graphicalProperties.solidFill = "8DBF5A"
        ch2.y_axis.number_format = "0%"
        ws.add_chart(ch2, "I26")

        # ---------------- Master Data ----------------
        ws = wb.create_sheet("Master Data")
        ws["A1"], ws["A1"].font = f"Sales by item – {period}", title_font
        ws["A2"] = "One row per item, both systems combined, sorted by sales."
        cols = ["Rank", "Item", "Category", "Units Sold", "Sales (AED)", "Avg Price per Unit (AED)", "Share of Sales",
                "Cumulative Share", "Price Band", "Name in Zoho", "Name in Vyapar"]
        header(ws, 4, cols)
        g = rep["master"]
        write_rows(ws, 5, [(x.rank, x.product, x.category, x.units, x.sales, x.avg_price, x.share, x.cum_share, x.band,
                            x.zoho_names, x.vyapar_names) for x in g.itertuples()],
                   [int_fmt, None, None, int_fmt, money, money, pct_fmt, pct_fmt, None, None, None])
        widths(ws, [7, 46, 12, 11, 14, 14, 11, 12, 14, 40, 40])
        ws.freeze_panes = "C5"
        ws.auto_filter.ref = f"A4:K{4 + len(g)}"

        # ---------------- Top Items ----------------
        ws = wb.create_sheet("Top Items")
        ws["A1"], ws["A1"].font = f"Top items – {period}", title_font
        r = 3
        t_cols = ["#", "Item", "Category", "Units Sold", "Sales (AED)", "Share of Sales"]
        anchors = {}

        def block(title, t):
            nonlocal r
            ws.cell(r, 1, title).font = h_font
            header(ws, r + 1, t_cols)
            first = r + 2
            end = write_rows(ws, first, [(i + 1, x.product, x.category, x.units, x.sales, x.share) for i, x in enumerate(t.itertuples())],
                             [int_fmt, None, None, int_fmt, money, pct_fmt])
            anchors[title] = (first, end - 1)
            r = end + 1

        block("Top 10 by sales value", rep["top_value"])
        block("Top 10 by units sold", rep["top_units"])
        for c_name, t in rep["top_by_cat"].items():
            if len(t):
                block(f"{c_name} – top {len(t)} by sales value", t)
        block(f"Slow movers – {len(rep['slow'])} items with {SLOW_UNITS} units or fewer", rep["slow"])
        widths(ws, [5, 50, 12, 11, 14, 12])
        for title, col, color in (("Top 10 by sales value", 5, GREEN), ("Top 10 by units sold", 4, BROWN)):
            f, l = anchors[title]
            chx = BarChart(); chx.type = "bar"; chx.title = title + (" (AED)" if col == 5 else ""); chx.height, chx.width = 9, 16
            chx.add_data(Reference(ws, min_col=col, min_row=f, max_row=l), titles_from_data=False)
            chx.set_categories(Reference(ws, min_col=2, min_row=f, max_row=l))
            chx.legend = None
            chx.y_axis.scaling.orientation = "minMax"; chx.x_axis.scaling.orientation = "maxMin"
            chx.series[0].graphicalProperties.solidFill = color
            ws.add_chart(chx, "H3" if col == 5 else "H22")

        # ---------------- Monthly by item ----------------
        ws = wb.create_sheet("Monthly by Item")
        ws["A1"], ws["A1"].font = f"Sales and units by item and month – {period}", title_font
        d_m = rep["master"][["product", "category"]]
        mi = rep["_monthly_items"] if "_monthly_items" in rep else None
        if mi is not None:
            labels = [rep["month_label"].get(k, str(k)) for k in mi["sales"].columns]
            header(ws, 3, ["Item", "Category"] + [f"{l} – AED" for l in labels] + [f"{l} – units" for l in labels])
            rows = []
            for x in d_m.itertuples():
                s = mi["sales"].loc[x.product] if x.product in mi["sales"].index else pd.Series(0.0, index=mi["sales"].columns)
                u = mi["units"].loc[x.product] if x.product in mi["units"].index else pd.Series(0.0, index=mi["units"].columns)
                rows.append([x.product, x.category] + list(s) + list(u))
            write_rows(ws, 4, rows, [None, None] + [money] * len(labels) + [int_fmt] * len(labels))
            widths(ws, [46, 12] + [16] * (2 * len(labels)))
            ws.freeze_panes = "C4"

        wb.remove(wb["Sheet"]) if "Sheet" in wb.sheetnames else None
    return buf.getvalue()


def monthly_items(df, start, end):
    d = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))]
    return {"sales": d.pivot_table(index="product", columns="month", values="amount", aggfunc="sum", fill_value=0.0),
            "units": d.pivot_table(index="product", columns="month", values="qty", aggfunc="sum", fill_value=0.0)}


def build_with_items(conn, start, end, df=None):
    df = A.load_sales(conn) if df is None else df
    rep = build(conn, start, end, df)
    if rep is not None:
        rep["_monthly_items"] = monthly_items(df, start, end)
    return rep
