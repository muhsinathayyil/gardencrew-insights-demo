"""Made-up demo data shaped like real Zoho API responses and Vyapar exports.

Everything here is invented for the public demo: plant list, prices, customers,
quantities and stock. It follows the shape of a UAE plant nursery (AED prices,
three sales categories, a cool-season peak from October to March and a quiet
summer) without using any client's real data.
"""
import datetime as dt
import random

import numpy as np
import pandas as pd

SCALE = 0.8  # overall size of the made-up business

# zoho name, vyapar name (deliberately different spellings), category,
# base units/month, price (AED), season profile, grow weeks (nursery-grown only)
PLANTS = [
    # Imported: indoor and specimen plants bought in, sold in small quantities
    ("Areca Palm 120cm", "ARECA PALM 120 CM", "Imported", 70, 95, "indoor", 0),
    ("Ficus Lyrata 150cm", "Ficus Lyrata 1.5m", "Imported", 25, 180, "indoor", 0),
    ("Monstera Deliciosa 17cm", "Monstera 17cm", "Imported", 60, 65, "indoor", 0),
    ("Zamioculcas ZZ 21cm", "ZZ Plant 21 cm", "Imported", 45, 85, "indoor", 0),
    ("Sansevieria Laurentii 14cm", "Snake Plant 14cm", "Imported", 90, 38, "indoor", 0),
    ("Spathiphyllum 17cm", "Peace Lilly 17 cm", "Imported", 80, 42, "events", 0),
    ("Phalaenopsis Orchid 2 Spike", "Orchid 2 spike white", "Imported", 110, 75, "events", 0),
    ("Olive Tree 180cm", "Olive Tree 1.8m", "Imported", 8, 650, "landscape", 0),
    ("Ficus Bonsai 30cm", "Bonsai Ficus 30cm", "Imported", 20, 140, "events", 0),
    ("Strelitzia Nicolai 160cm", "Strelitzia 160 cm", "Imported", 15, 260, "indoor", 0),
    ("Calathea Mix 14cm", "Calathea 14cm", "Imported", 70, 35, "indoor", 0),
    ("Dracaena Marginata 120cm", "Dracena Marginata 120cm", "Imported", 25, 120, "indoor", 0),
    ("Anthurium Red 14cm", "Anthurium red 14 cm", "Imported", 65, 45, "events", 0),
    ("Kentia Palm 150cm", "Kentia palm 1.5m", "Imported", 6, 420, "indoor", 0),
    # Nursery: grown locally, sold in larger quantities (bedding plants, shrubs, hedges)
    ("Petunia Mix 10cm", "Petunia 10cm", "Nursery", 900, 6, "cool_season", 8),
    ("Vinca Periwinkle 10cm", "Vinca 10 cm", "Nursery", 800, 5, "cool_season", 7),
    ("Salvia Red 10cm", "Salvia red 10cm", "Nursery", 400, 6, "cool_season", 8),
    ("Bougainvillea 3 Gallon", "Bougainvillea 3gl", "Nursery", 220, 35, "landscape", 20),
    ("Ixora Red 2 Gallon", "Ixora 2 gallon", "Nursery", 200, 25, "landscape", 18),
    ("Hibiscus 3 Gallon", "Hibiscus 3gl", "Nursery", 150, 30, "landscape", 16),
    ("Arabian Jasmine 2 Gallon", "Arabian Jasmine 2gl", "Nursery", 160, 22, "landscape", 14),
    ("Desert Rose Adenium 20cm", "Adenium 20cm", "Nursery", 80, 40, "indoor", 30),
    ("Aloe Vera 15cm", "Aloevera 15cm", "Nursery", 140, 15, "flat", 10),
    ("Lantana Mix 1 Gallon", "Lantana 1gl", "Nursery", 300, 12, "cool_season", 10),
    ("Duranta Gold 1 Gallon", "Duranta Golden 1 gl", "Nursery", 600, 8, "landscape", 12),
    ("Portulaca Hanging Basket", "Portulaca basket", "Nursery", 120, 18, "cool_season", 9),
    ("Dianthus Mix 10cm", "Dianthus 10 cm", "Nursery", 500, 6, "cool_season", 9),
    ("Sesuvium Ground Cover Tray", "Sesuvium tray", "Nursery", 250, 14, "landscape", 8),
    ("Ficus Nitida 5 Gallon", "Ficus Nitida 5gl", "Nursery", 120, 45, "landscape", 26),
    ("Gazania Mix 10cm", "Gazania 10cm", "Nursery", 450, 6, "cool_season", 8),
    # Trading: soil, pots and garden supplies
    ("Potting Soil 50L", "Potting Soil 50 Ltr", "Trading", 150, 28, "flat", 0),
    ("Ceramic Pot White 30cm", "Ceramic pot white 30cm", "Trading", 40, 55, "events", 0),
    ("Plastic Pot Black 25cm", "Black pot 25 cm", "Trading", 300, 6, "flat", 0),
    ("Slow Release Fertilizer 1kg", "Fertilizer slow release 1kg", "Trading", 60, 25, "flat", 0),
    ("Decorative Pebbles 5kg", "White pebbles 5kg", "Trading", 70, 18, "flat", 0),
    ("Coco Peat Block 5kg", "Cocopeat 5 kg", "Trading", 90, 16, "flat", 0),
]

# Zoho sales account per category (the app reads the category from it)
CATEGORY_ACCOUNT = {"Imported": "Imported Plants Sales", "Nursery": "Nursery Sales", "Trading": "Trading Revenue"}

# Monthly multipliers, January..December, for a UAE climate
PROFILES = {
    "cool_season": [1.5, 1.4, 1.2, 0.8, 0.5, 0.3, 0.25, 0.3, 0.7, 1.6, 1.8, 1.6],   # bedding plants
    "landscape":   [1.3, 1.3, 1.2, 1.0, 0.7, 0.5, 0.4, 0.5, 0.8, 1.4, 1.5, 1.3],    # villa and project planting
    "indoor":      [1.1, 1.0, 1.0, 0.85, 0.7, 0.55, 0.45, 0.5, 0.8, 1.15, 1.3, 1.25],  # many residents travel in summer
    "events":      [1.0, 1.4, 1.3, 1.0, 0.8, 0.6, 0.55, 0.6, 0.85, 1.0, 1.1, 1.5],    # gifting peaks
    "flat":        [1.1, 1.1, 1.0, 0.9, 0.7, 0.5, 0.45, 0.5, 0.8, 1.1, 1.2, 1.2],
}

# Typical units per invoice line, by category
LINE_QTY = {"Imported": (1, 6), "Nursery": (5, 40), "Trading": (2, 15)}

CUSTOMERS = ["Walk-in", "Walk-in", "Walk-in", "Walk-in", "Palm Vista Landscaping LLC", "Al Noor Villas",
             "Desert Bloom Events", "Green Oasis Facilities Mgmt", "Marina Heights Owners", "Mariam K", "Ahmed S",
             "Fatima A", "Seaside Café", "Blue Lagoon Hotel Apartments"]

DECLINING = 11  # Dracaena Marginata: sales fade out, stock sits unsold
RISING = 2      # Monstera: taking off recently


def _units(plant_idx, base, profile, month_date, rng, share):
    months_in = (month_date.year - 2025) * 12 + month_date.month
    trend = SCALE * (1 + 0.01 * months_in)
    if plant_idx == DECLINING:
        trend *= max(0.0, 1.4 - 0.12 * months_in)
    if plant_idx == RISING:
        trend *= 1 + max(0, months_in - 16) * 0.09
    mean = base * PROFILES[profile][month_date.month - 1] * trend * share
    return max(0, int(rng.poisson(max(mean, 0.01))))


def generate(start=dt.date(2024, 11, 1), end=dt.date(2026, 11, 28), seed=11):
    """Returns (zoho_invoices, zoho_items, vyapar_sales_df, vyapar_stock_df)."""
    rng = np.random.default_rng(seed)
    pyr = random.Random(seed)
    zoho_lines, vy_lines = [], []
    month = start.replace(day=1)
    while month <= end:
        days_in = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - month
        last_day = min(month + days_in - dt.timedelta(days=1), end)
        for i, (zname, vname, cat, base, price, prof, _) in enumerate(PLANTS):
            lo, hi = LINE_QTY[cat]
            for system, share, bucket in (("zoho", 0.45, zoho_lines), ("vyapar", 0.55, vy_lines)):
                units = _units(i, base, prof, month, rng, share)
                while units > 0:
                    q = min(units, int(rng.integers(lo, hi + 1)))
                    # an occasional landscaping order takes a large batch of nursery stock
                    if cat == "Nursery" and rng.random() < 0.02:
                        q = min(units, int(rng.integers(150, 600)))
                    units -= q
                    day = month + dt.timedelta(days=int(rng.integers(0, (last_day - month).days + 1)))
                    bucket.append((day, zname if system == "zoho" else vname, q, price, pyr.choice(CUSTOMERS)))
        month = month + days_in

    # Zoho: group lines into invoices of 1-4 lines
    names = [p[0] for p in PLANTS]
    zoho_lines.sort()
    invoices, n = [], 1
    i = 0
    while i < len(zoho_lines):
        k = pyr.randint(1, 4)
        group = zoho_lines[i:i + k]
        i += k
        d = group[0][0]
        inv_id = str(900000 + n)
        invoices.append({
            "invoice_id": inv_id, "invoice_number": f"INV-{n:05d}", "date": d.isoformat(),
            "status": "paid" if pyr.random() > 0.03 else "void", "customer_name": group[0][4],
            "last_modified_time": f"{d.isoformat()}T12:00:00+0400", "exchange_rate": 1.0,
            "line_items": [
                {"line_item_id": f"{inv_id}{j}", "item_id": str(5000 + names.index(name)),
                 "name": name, "quantity": q, "rate": price, "item_total": q * price}
                for j, (_, name, q, price, _) in enumerate(group)
            ],
        })
        n += 1
    items = [
        {"item_id": str(5000 + i), "name": p[0], "status": "active", "product_type": "goods", "rate": p[4],
         "account_name": CATEGORY_ACCOUNT[p[2]], "purchase_rate": round(p[4] * 0.45),
         "stock_on_hand": int(p[3] * 0.5 * rng.uniform(0.2, 1.6)), "sku": f"DM-{i:03d}"}
        for i, p in enumerate(PLANTS)
    ]

    # Vyapar: one row per item per invoice, like an item-wise sale report
    vy = []
    for n_, (d, name, q, price, cust) in enumerate(sorted(vy_lines)):
        vy.append({"Date": d.strftime("%d/%m/%Y"), "Invoice No.": f"{1000 + n_}", "Party Name": cust,
                   "Transaction Type": "Sale", "Item Name": name, "Quantity": q, "Price/Unit": price, "Amount": q * price})
    vy.append({"Date": "24/11/2026", "Invoice No.": "R-12", "Party Name": "Mariam K", "Transaction Type": "Sale Return",
               "Item Name": "Peace Lilly 17 cm", "Quantity": 2, "Price/Unit": 42, "Amount": 84})
    vy.append({"Date": "25/11/2026", "Invoice No.": "P-88", "Party Name": "Supplier", "Transaction Type": "Purchase",
               "Item Name": "Ceramic pot white 30cm", "Quantity": 50, "Price/Unit": 25, "Amount": 1250})
    sales = pd.DataFrame(vy)
    stock = pd.DataFrame([
        {"Item Name": p[1], "Category": p[2], "Sale Price": p[4], "Purchase Price": round(p[4] * 0.45),
         "Stock Qty": int(p[3] * 0.6 * rng.uniform(0.2, 1.6)), "Stock Value": 0}
        for p in PLANTS
    ])
    stock.loc[0, "Stock Qty"] = 6          # Areca nearly out
    stock.loc[DECLINING, "Stock Qty"] = 85  # Dracaena sitting unsold
    stock["Stock Value"] = stock["Stock Qty"] * stock["Purchase Price"]
    return invoices, items, sales, stock


def write_vyapar_excel(sales, path, title="Sale Report"):
    """Mimic a Vyapar export: business name and period above the real header row."""
    with pd.ExcelWriter(path, engine="openpyxl") as xl:
        pd.DataFrame([["Demo Nursery"], [title], ["Duration: 01/11/2024 to 28/11/2026"], [""]]).to_excel(
            xl, index=False, header=False)
        sales.to_excel(xl, index=False, startrow=4)
        n = len(sales) + 6
        pd.DataFrame([["Total", "", "", "", "", sales.iloc[:, 5].sum() if sales.shape[1] > 5 else ""]]).to_excel(
            xl, index=False, header=False, startrow=n)


class FakeZohoClient:
    """Stands in for ZohoClient in tests and the demo: same get/paged interface, no network."""

    def __init__(self, invoices, items, creditnotes=None):
        self.invoices = {i["invoice_id"]: i for i in invoices}
        self.items = items
        self.creditnotes = {c["creditnote_id"]: c for c in (creditnotes or [])}
        self.calls = 0

    def get(self, path, **params):
        self.calls += 1
        if path.startswith("/invoices/"):
            return {"code": 0, "invoice": self.invoices[path.split("/")[-1]]}
        if path.startswith("/creditnotes/"):
            return {"code": 0, "creditnote": self.creditnotes[path.split("/")[-1]]}
        if path.startswith("/items/"):
            return {"code": 0, "item": next(i for i in self.items if i["item_id"] == path.split("/")[-1])}
        raise KeyError(path)

    def paged(self, path, key, **params):
        self.calls += 1
        if path == "/items":
            yield from self.items
        elif path == "/invoices":
            start = params.get("date_start", "0000")
            for inv in self.invoices.values():
                if inv["date"] >= start:
                    yield {k: v for k, v in inv.items() if k != "line_items"}
        elif path == "/creditnotes":
            for c in self.creditnotes.values():
                yield {k: v for k, v in c.items() if k != "line_items"}


def load_demo(conn, folder):
    """Fill a (demo) database the same way real data arrives: Zoho sync + Vyapar uploads."""
    from pathlib import Path

    from . import db, importer, zoho

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    invoices, items, sales, stock = generate()
    # Zoho from April 2026 (the data start date), Vyapar uploads only from mid-May.
    sales = sales[pd.to_datetime(sales["Date"], dayfirst=True) >= "2026-05-12"].reset_index(drop=True)
    s_path = folder / "vyapar_item_sales.xlsx"
    write_vyapar_excel(sales, s_path)
    zoho.sync(conn, FakeZohoClient(invoices, items), budget=10**6, today=dt.date(2026, 11, 28))
    t, m = importer.detect(importer.read_raw(str(s_path)), "sales")
    importer.save_sales(conn, importer.parse_sales(t, m)[0], file_name=s_path.name)
    # Vyapar stock summaries are exported one category at a time, like the real workflow
    for cat, part in stock.groupby("Category"):
        st_path = folder / f"vyapar_stock_summary_{cat}.xlsx"
        write_vyapar_excel(part.drop(columns="Category").reset_index(drop=True), st_path, title="Stock Summary Report")
        t, m = importer.detect(importer.read_raw(str(st_path)), "stock")
        importer.save_stock(conn, importer.parse_stock(t, m), file_name=st_path.name, as_of="2026-11-28", category=cat)
    grow = {p[0]: p[6] for p in PLANTS if p[6]}
    for r in conn.execute("SELECT id, name FROM products").fetchall():
        if r["name"] in grow:
            conn.execute("UPDATE products SET grow_weeks = ?, loss_pct = 8 WHERE id = ?", (grow[r["name"]], r["id"]))
    conn.commit()
    # The nursery has already confirmed most name matches; leave a few waiting so the
    # matching screen has something to show.
    from . import mapping

    expected = {p[1]: p[0] for p in PLANTS}
    queue = mapping.review_queue(conn).sort_values("score", ascending=False)
    for r in queue.iloc[:-4].itertuples():
        mapping.decide(conn, r.source, r.item_key, expected.get(r.item_name) == r.proposed_match)
    zoho.apply_categories(conn)
    db.set_setting(conn, "is_demo", "1")
