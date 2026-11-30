"""The monthly report: numbers + a plain-English summary, as PDF and Excel."""
import io

import pandas as pd
from fpdf import FPDF

from . import analytics as A
from . import forecast as F
from .util import inr, pct, short_inr


def build(conn, month, df=None):
    df = A.load_sales(conn) if df is None else df
    k = A.month_kpis(df, month)
    products = A.product_table(df, month, month)
    momentum = A.momentum(df, month)
    stock = A.stock_health(conn, df)
    fc_long, fc_sum = F.forecast_all(df)
    plan = F.production_plan(conn, df, fc_long)
    quality = A.data_quality(conn)
    rep = {
        "month": month, "kpis": k, "products": products, "momentum": momentum, "stock": stock,
        "forecast": fc_sum, "plan": plan, "quality": quality,
    }
    rep["as_of"] = A.data_end(df).strftime("%d %b %Y")
    # Stock has its own date (the stock summary's date), which can differ from the last sale.
    st_as_of = stock["as_of"].max() if not stock.empty else None
    rep["stock_as_of"] = pd.Timestamp(st_as_of).strftime("%d %b %Y") if st_as_of else rep["as_of"]
    rep["history_months"] = A.history_months(df)
    rep["summary"] = narrative(rep)
    return rep


def _n(n, word="plant"):
    return f"{n} {word}" + ("" if n == 1 else "s")


def narrative(rep):
    m, k = rep["month"], rep["kpis"]
    lines = []
    s = f"Sales in {m.strftime('%B %Y')} were {inr(k['revenue'])} from {k['units']:,.0f} plants across {k['orders']:,} orders"
    comps = []
    if k["vs_prev"] is not None:
        comps.append(f"{pct(k['vs_prev'])} vs last month")
    if k["vs_ly"] is not None:
        comps.append(f"{pct(k['vs_ly'])} vs {(m - 12).strftime('%b %Y')}")
    lines.append(s + (f" ({', '.join(comps)})." if comps else "."))
    src = k["by_source"]
    if len(src) > 1 and k["revenue"]:
        lines.append("By system: " + ", ".join(f"{name.title()} {inr(v)} ({v / k['revenue']:.0%})" for name, v in src.items()) + ".")
    for note in k.get("notes", []):
        lines.append("Note: " + note)
    if k["returns"] > 0:
        lines.append(f"Returns: {inr(k['returns'])}.")
    p = rep["products"]
    if not p.empty:
        top = p.iloc[0]
        top5 = p.head(5)["share"].sum()
        lines.append(f"Top seller: {top['product']} ({inr(top['revenue'])}, {top['units']:,.0f} units). The top 5 plants made {top5:.0%} of sales.")
        a = (p["abc"] == "A").sum()
        lines.append(f"{a} of {len(p)} plants sold brought in about 80% of revenue (class A): keep these in stock first.")
    mo = rep["momentum"]
    if not mo.empty:
        big = mo[mo["recent"] >= mo["recent"].quantile(0.5)]
        up = big[big["trend"] == "Rising"].sort_values("change", ascending=False).head(3)
        down = big[big["trend"] == "Declining"].sort_values("change").head(3)
        if len(up):
            lines.append("Growing (last 3 months vs the 3 before): " + ", ".join(f"{r.product} ({pct(r.change)})" for r in up.itertuples()) + ".")
        if len(down):
            lines.append("Slowing: " + ", ".join(f"{r.product} ({pct(r.change)})" for r in down.itertuples()) + ".")
    st = rep["stock"]
    if not st.empty:
        low = st[st["status"].isin(["Low", "Out of stock"])]
        dead = st[st["status"] == "Dead stock"]
        if len(low):
            lines.append(f"{_n(len(low))} {'is' if len(low) == 1 else 'are'} out of stock or under 2 weeks of cover: " + ", ".join(low.head(5)["product"]) + ("…" if len(low) > 5 else "") + ".")
        if len(dead):
            lines.append(f"{_n(len(dead))} ({short_inr(dead['stock_value'].sum())} of stock) {'has' if len(dead) == 1 else 'have'}n't sold in 90+ days: consider discounting or bundling.")
    plan = rep["plan"]
    if not plan.empty:
        go = plan[plan["start_qty"] > 0].head(5)
        if len(go):
            lines.append("Start growing now: " + ", ".join(f"{r.start_qty:,} × {r.product}" for r in go.itertuples()) + ".")
    hm = rep.get("history_months", 12)
    if hm < 12:
        lines.append(f"Forecasts use {hm} months of history, so they follow recent trends; seasonal peaks "
                     "that repeat every year are learnt automatically once 12 months of data exist.")
    q = rep["quality"]
    if q["review_links"]:
        lines.append(f"Note: {q['review_links']} product names still need a Zoho↔Vyapar match confirmed; figures for those plants may shift slightly.")
    return lines


# --- Excel ---
def to_excel(rep):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        pd.DataFrame({"Summary": rep["summary"]}).to_excel(xl, sheet_name="Summary", index=False)
        from . import config

        if config.LOGO_FLAT.exists():
            from openpyxl.drawing.image import Image as XlImage

            logo = XlImage(str(config.LOGO_FLAT))
            logo.width, logo.height = 170, 151  # keeps the logo's 1.13:1 shape
            xl.sheets["Summary"].add_image(logo, "D1")
        k = rep["kpis"]
        pd.DataFrame(
            [("Revenue", k["revenue"]), ("Units", k["units"]), ("Orders", k["orders"]), ("Average order", k["aov"]),
             ("Returns", k["returns"]), ("vs last month", k["vs_prev"]), ("vs same month last year", k["vs_ly"])]
            + [(f"Revenue – {s.title()}", v) for s, v in k["by_source"].items()],
            columns=["Measure", "Value"],
        ).to_excel(xl, sheet_name="Summary", index=False, startrow=len(rep["summary"]) + 2)
        cols = {"product": "Plant", "category": "Category", "units": "Units", "revenue": "Revenue", "orders": "Orders",
                "avg_price": "Avg price", "share": "Share", "abc": "Class", "change": "vs prev month", "trend": "Trend"}
        if not rep["products"].empty:
            rep["products"][list(cols)].rename(columns=cols).to_excel(xl, sheet_name="Products", index=False)
        if not rep["stock"].empty:
            rep["stock"][["product", "stock", "stock_value", "per_day", "days_cover", "days_since_sale", "status"]].rename(
                columns={"product": "Plant", "stock": "Stock", "stock_value": "Stock value", "per_day": "Sold per day (90d)",
                         "days_cover": "Days of cover", "days_since_sale": "Days since last sale", "status": "Status"}
            ).to_excel(xl, sheet_name="Stock", index=False)
        if not rep["forecast"].empty:
            rep["forecast"].rename(columns={"product": "Plant", "method": "Method", "next_3_months": "Forecast next 3 months",
                                            "last_3_months": "Sold last 3 months", "avg_month_last_year": "Avg month (last 12)",
                                            "error_pct": "Typical error"}).to_excel(xl, sheet_name="Forecast", index=False)
        if not rep["plan"].empty:
            rep["plan"].rename(columns={"product": "Plant", "start_qty": "Start now", "ready_on": "Ready on", "stock": "Stock",
                                        "growing": "Already growing", "demand_until_ready": "Demand until ready",
                                        "demand_after_ready": "Demand after ready", "grow_weeks": "Grow weeks",
                                        "loss_pct": "Loss %", "uses_defaults": "Default grow/loss used", "note": "Note"}
                               ).to_excel(xl, sheet_name="Production plan", index=False)
        for ws in xl.sheets.values():
            for col in ws.columns:
                width = max(len(str(c.value or "")) for c in col[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 60)
    return buf.getvalue()


# --- PDF ---
def _rs(x):
    return inr(x)


def _latin(s):
    return (str(s).replace("–", "-").replace("↔", "/").replace("…", "...")
            .replace("×", "x").replace("’", "'").encode("latin-1", "replace").decode("latin-1"))


class _PDF(FPDF):
    title_text = ""

    def header(self):
        from . import config

        top = self.get_y()
        if config.LOGO_FLAT.exists():
            # Logo top-right on every page; it's ~1.13:1, so 22 mm wide is ~19.5 mm tall.
            self.image(str(config.LOGO_FLAT), x=self.w - self.r_margin - 22, y=6, w=22)
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(59, 119, 58)
        self.cell(0, 6, _latin(self.title_text), align="L")
        self.set_y(max(top + 8, 28 if config.LOGO_FLAT.exists() else 0))

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(130)
        self.cell(0, 6, f"Page {self.page_no()}", align="C")


def _keep_space(pdf, needed=45):
    """Start a new page rather than leave a heading stranded at the bottom."""
    if pdf.get_y() > 297 - 15 - needed:
        pdf.add_page()


def _table(pdf, headers, rows, widths, aligns=None):
    aligns = aligns or ["L"] + ["R"] * (len(headers) - 1)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_fill_color(232, 240, 230)
    for h, w, a in zip(headers, widths, aligns):
        pdf.cell(w, 7, _latin(h), border=0, align=a, fill=True)
    pdf.ln()
    pdf.set_font("Helvetica", "", 8.5)
    for i, row in enumerate(rows):
        if pdf.get_y() > 270:
            pdf.add_page()
        fill = i % 2 == 1
        pdf.set_fill_color(247, 249, 246)
        for v, w, a in zip(row, widths, aligns):
            pdf.cell(w, 6, _latin(v)[: int(w / 1.7)], align=a, fill=fill)
        pdf.ln()
    pdf.ln(4)


def to_pdf(rep, business="Garden Crew"):
    m, k = rep["month"], rep["kpis"]
    as_of = rep.get("as_of", "")
    pdf = _PDF()
    pdf.title_text = f"{business} - Monthly sales & stock report - {m.strftime('%B %Y')}"
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(30, 60, 35)
    pdf.cell(0, 10, _latin(f"{m.strftime('%B %Y')} report"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0)

    tiles = [("Revenue", _rs(k["revenue"])), ("Units", f"{k['units']:,.0f}"), ("Orders", f"{k['orders']:,}"),
             ("vs last month", pct(k["vs_prev"])), ("vs last year", pct(k["vs_ly"]))]
    pdf.ln(2)
    for label, val in tiles:
        x = pdf.get_x()
        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(110)
        pdf.cell(37, 5, _latin(label))
        pdf.set_xy(x, pdf.get_y() + 5)
        pdf.set_font("Helvetica", "B", 13)
        pdf.set_text_color(20)
        pdf.cell(37, 8, _latin(val))
        pdf.set_xy(x + 38, pdf.get_y() - 5)
    pdf.ln(16)

    _keep_space(pdf)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "Summary", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9.5)
    for line in rep["summary"]:
        pdf.multi_cell(0, 5.2, _latin("- " + line), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(0.8)
    pdf.ln(3)

    p = rep["products"]
    if not p.empty:
        _keep_space(pdf)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Top 10 plants", new_x="LMARGIN", new_y="NEXT")
        _table(pdf, ["Plant", "Units", "Revenue", "Share", "vs prev", "Class", "Trend"],
               [[r.product, f"{r.units:,.0f}", _rs(r.revenue), pct(r.share, False), pct(r.change), r.abc, r.trend]
                for r in p.head(10).itertuples()],
               [66, 18, 28, 16, 18, 14, 22])
        bottom = p[p["units"] > 0].tail(5).iloc[::-1]
        _keep_space(pdf)
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Slowest sellers this month", new_x="LMARGIN", new_y="NEXT")
        _table(pdf, ["Plant", "Units", "Revenue", "Trend"],
               [[r.product, f"{r.units:,.0f}", _rs(r.revenue), r.trend] for r in bottom.itertuples()], [96, 24, 32, 30])

    plan = rep["plan"]
    if not plan.empty:
        go = plan[plan["start_qty"] > 0].head(15)
        if len(go):
            _keep_space(pdf)
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 8, f"What to start growing now (as of {as_of})", new_x="LMARGIN", new_y="NEXT")
            _table(pdf, ["Plant", "Start", "Ready on", "Stock", "Growing", "Demand to ready"],
                   [[r.product + (" *" if r.uses_defaults else ""), f"{r.start_qty:,}", r.ready_on.strftime("%d %b"),
                     f"{r.stock:,.0f}", f"{r.growing:,.0f}", f"{r.demand_until_ready:,}"] for r in go.itertuples()],
                   [66, 20, 24, 22, 22, 28])
            if go["uses_defaults"].any():
                pdf.set_font("Helvetica", "I", 8)
                pdf.multi_cell(0, 4.5, "* Uses the default grow time / loss %. Set the real values per plant in the app for sharper numbers.",
                               new_x="LMARGIN", new_y="NEXT")
                pdf.ln(3)

    st = rep["stock"]
    if not st.empty:
        watch = st[st["status"].isin(["Out of stock", "Low", "Dead stock", "Overstocked"])].head(20)
        if len(watch):
            _keep_space(pdf)
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 8, f"Stock to act on (stock as of {rep.get('stock_as_of', as_of)})", new_x="LMARGIN", new_y="NEXT")
            _table(pdf, ["Plant", "Status", "Stock", "Days of cover", "Days since sale"],
                   [[r.product, r.status, f"{r.stock:,.0f}", "-" if pd.isna(r.days_cover) else f"{r.days_cover:,.0f}",
                     "-" if pd.isna(r.days_since_sale) else f"{r.days_since_sale:,.0f}"] for r in watch.itertuples()],
                   [70, 30, 24, 28, 30])
    return bytes(pdf.output())
