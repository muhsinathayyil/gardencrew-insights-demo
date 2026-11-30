"""Zoho Books sync (read-only).

The first run pulls history (default 24 months). Later runs only fetch invoices
and credit notes whose last-modified time changed. Zoho limits calls per day
(1,000 on the free plan), so a run stops cleanly at its call budget and the
next run carries on where it left off.
"""
import datetime as dt
import time

import requests

from . import config, db
from .util import normalize


class ZohoError(Exception):
    pass


class ZohoNotFound(ZohoError):
    """Zoho lists a document but says it doesn't exist when it's opened."""


class ZohoClient:
    def __init__(self, creds=None, min_interval=0.65, session=None):
        self.creds = creds or config.zoho_credentials()
        missing = [k for k in ("client_id", "client_secret", "refresh_token") if not self.creds.get(k)]
        if missing:
            raise ZohoError("Zoho isn't connected yet (missing " + ", ".join(missing) + " in .env). See README, step 2.")
        self.http = session or requests.Session()
        self.min_interval = min_interval
        self.calls = 0
        self._token = None
        self._token_expiry = 0.0
        self._last_call = 0.0

    # --- auth ---
    def _refresh(self):
        r = self.http.post(
            f"{config.ZOHO_ACCOUNTS_URL}/oauth/v2/token",
            params={
                "refresh_token": self.creds["refresh_token"],
                "client_id": self.creds["client_id"],
                "client_secret": self.creds["client_secret"],
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
        data = r.json() if r.content else {}
        if "access_token" not in data:
            raise ZohoError(f"Zoho login failed: {data.get('error') or r.status_code}. Reconnect Zoho (README, step 2).")
        self._token = data["access_token"]
        self._token_expiry = time.time() + int(data.get("expires_in", 3600)) - 120

    def _headers(self):
        if not self._token or time.time() > self._token_expiry:
            self._refresh()
        return {"Authorization": f"Zoho-oauthtoken {self._token}"}

    # --- requests ---
    def get(self, path, org=True, **params):
        if org:
            if not self.creds.get("org_id"):
                raise ZohoError("ZOHO_ORG_ID is missing in .env.")
            params["organization_id"] = self.creds["org_id"]
        for attempt in range(4):
            wait = self.min_interval - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.time()
            self.calls += 1
            r = self.http.get(f"{config.ZOHO_API_BASE}{path}", headers=self._headers(), params=params, timeout=60)
            if r.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if r.status_code == 429:
                time.sleep(60 * (attempt + 1))
                continue
            try:
                data = r.json()
            except ValueError:
                raise ZohoError(f"Zoho returned HTTP {r.status_code} for {path}") from None
            if r.status_code == 404 or "does not exist" in str(data.get("message", "")).lower():
                raise ZohoNotFound(f"Zoho {path}: {data.get('message') or r.status_code}")
            if r.status_code >= 400 or data.get("code", 0) != 0:
                raise ZohoError(f"Zoho {path}: {data.get('message') or r.status_code}")
            return data
        raise ZohoError(f"Zoho kept refusing {path} (rate limit). Try again later.")

    def paged(self, path, key, **params):
        page = 1
        while True:
            data = self.get(path, page=page, per_page=200, **params)
            yield from data.get(key, [])
            if not data.get("page_context", {}).get("has_more_page"):
                return
            page += 1


def exchange_grant_code(code, creds=None, session=None):
    """One-time: turn the Self Client grant code into a long-lived refresh token."""
    creds = creds or config.zoho_credentials()
    http = session or requests
    r = http.post(
        f"{config.ZOHO_ACCOUNTS_URL}/oauth/v2/token",
        params={
            "code": code.strip(),
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    data = r.json() if r.content else {}
    if "refresh_token" not in data:
        raise ZohoError(f"Couldn't connect: {data.get('error') or r.status_code}. Grant codes expire after a few minutes; generate a fresh one.")
    return data["refresh_token"]


def list_organizations(client):
    return [
        {"organization_id": o.get("organization_id"), "name": o.get("name")}
        for o in client.get("/organizations", org=False).get("organizations", [])
    ]


# --- sync ---
DOC_TYPES = [
    # doc_type, list path, list key, id field, detail key, sign
    ("invoice", "/invoices", "invoices", "invoice_id", "invoice", 1),
    ("creditnote", "/creditnotes", "creditnotes", "creditnote_id", "creditnote", -1),
]
SKIP_STATUSES = {"void", "draft"}


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def doc_lines(doc, doc_type, sign):
    """Zoho invoice/credit note -> rows for sales_lines (amounts in base currency, before tax)."""
    doc_id = str(doc.get(f"{doc_type}_id") or doc.get("invoice_id") or doc.get("creditnote_id"))
    fx = _f(doc.get("exchange_rate"), 1.0) or 1.0
    rows = []
    for i, li in enumerate(doc.get("line_items") or []):
        name = (li.get("name") or li.get("description") or "Unnamed item").strip()
        item_id = str(li.get("item_id") or "").strip()
        qty = _f(li.get("quantity"))
        rate = _f(li.get("rate"))
        total = _f(li.get("item_total"), qty * rate)  # before VAT, even on VAT-inclusive invoices
        tax = sum(_f(t.get("tax_amount")) for t in (li.get("line_item_taxes") or []))
        rows.append(
            {
                "source": "zoho",
                "line_key": f"{doc_type}:{li.get('line_item_id') or f'{doc_id}:{i}'}",
                "doc_id": f"{doc_type}:{doc_id}",
                "doc_number": doc.get("invoice_number") or doc.get("creditnote_number"),
                "doc_type": "sale" if sign > 0 else "return",
                "date": doc.get("date"),
                "customer": doc.get("customer_name"),
                "item_key": item_id or "n:" + normalize(name),
                "item_name": name,
                "qty": sign * qty,
                "rate": rate * fx,
                "amount": sign * total * fx,
                "amount_with_tax": sign * (total + tax) * fx,
            }
        )
    return rows


def _replace_doc(conn, doc_key, rows):
    conn.execute("DELETE FROM sales_lines WHERE source = 'zoho' AND doc_id = ?", (doc_key,))
    conn.executemany(
        """INSERT INTO sales_lines(source, line_key, doc_id, doc_number, doc_type, date, customer, item_key, item_name, qty, rate, amount, amount_with_tax)
           VALUES (:source, :line_key, :doc_id, :doc_number, :doc_type, :date, :customer, :item_key, :item_name, :qty, :rate, :amount, :amount_with_tax)
           ON CONFLICT(source, line_key) DO UPDATE SET doc_id=excluded.doc_id, doc_number=excluded.doc_number,
             doc_type=excluded.doc_type, date=excluded.date, customer=excluded.customer, item_key=excluded.item_key,
             item_name=excluded.item_name, qty=excluded.qty, rate=excluded.rate, amount=excluded.amount,
             amount_with_tax=excluded.amount_with_tax""",
        rows,
    )


def _item_stock(item):
    for k in ("stock_on_hand", "available_stock", "actual_available_stock"):
        v = item.get(k)
        if v not in (None, ""):
            return _f(v)
    locs = item.get("locations") or item.get("warehouses") or []
    vals = [l.get("location_stock_on_hand", l.get("warehouse_stock_on_hand")) for l in locs]
    vals = [_f(v) for v in vals if v not in (None, "")]
    return sum(vals) if vals else None


# Zoho sales account -> category. Garden Crew's accounts name the category; any other account
# (e.g. "Project Works") is used as the category name as it is.
ACCOUNT_CATEGORY = {
    "Imported Plants Sales": "Imported",
    "Nursery Sales": "Nursery",
    "Trading Revenue": "Trading",
}


def sync_items(conn, client):
    """Read the item list (a few calls) and keep each item's type, sales account and cost."""
    items = list(client.paged("/items", "items"))
    conn.execute("DELETE FROM zoho_items")
    conn.executemany(
        "INSERT INTO zoho_items(item_key, name, item_type, product_type, account, purchase_rate, status) "
        "VALUES (?,?,?,?,?,?,?)",
        [
            (str(i["item_id"]), i.get("name") or "Unnamed item", i.get("item_type"), i.get("product_type"),
             i.get("account_name") or None, _f(i.get("purchase_rate"), None) or None, i.get("status"))
            for i in items
        ],
    )
    conn.commit()
    return items


def apply_categories(conn):
    from .mapping import apply_categories as _apply

    return _apply(conn)


def sync_stock(conn, client, progress, budget, items=None):
    items = items if items is not None else list(client.paged("/items", "items"))
    items = [i for i in items if (i.get("status") or "active") == "active"]
    # Only inventory-tracked goods have stock in Zoho; other item types never do.
    goods = [i for i in items if (i.get("product_type") or "goods") != "service"
             and (i.get("item_type") or "inventory") == "inventory"]
    today = dt.date.today().isoformat()
    rows, missing = [], []
    for it in goods:
        q = _item_stock(it)
        (rows if q is not None else missing).append((it, q))
    # The items list doesn't carry stock; fall back to each item's detail page (one call each).
    for n, (it, _) in enumerate(missing):
        if client.calls >= budget:
            break
        if progress:
            progress(f"Reading stock for {it.get('name')}", 0.1 * n / max(len(missing), 1))
        detail = client.get(f"/items/{it['item_id']}").get("item", {})
        q = _item_stock(detail)
        if q is not None:
            rows.append((it, q))
    complete = len(rows) >= len(goods)
    if rows:
        if complete:  # only clear old figures when every item was read this time
            conn.execute("DELETE FROM stock_levels WHERE source = 'zoho'")
        conn.executemany(
            "INSERT OR REPLACE INTO stock_levels(source, item_key, item_name, qty, value, as_of) VALUES ('zoho', ?, ?, ?, ?, ?)",
            [
                (str(it["item_id"]), it.get("name") or "Unnamed item", q,
                 # Valued at cost only; no purchase price in Zoho means the value is unknown (never the sale price).
                 q * _f(it.get("purchase_rate")) if _f(it.get("purchase_rate")) else None, today)
                for it, q in rows
            ],
        )
        conn.commit()
    return len(rows)


def sync(conn, client=None, progress=None, budget=None, today=None):
    """Pull Zoho Books into the local database. Returns a summary dict."""
    client = client or ZohoClient()
    budget = budget or int(db.get_setting(conn, "zoho_call_budget", "900"))
    today = today or dt.date.today()
    start = db.data_start(conn)
    stats = {"stock_items": 0, "docs_fetched": 0, "docs_removed": 0, "docs_waiting": 0, "lines": 0, "warnings": []}

    if progress:
        progress("Reading items", 0.02)
    try:
        items = sync_items(conn, client)
    except ZohoError as e:
        items = None
        stats["warnings"].append(f"Item list not read: {e}")

    # Invoices and credit notes come before stock, so sales are never held back by the API limit.
    for d_i, (doc_type, path, key, id_field, detail_key, sign) in enumerate(DOC_TYPES):
        if progress:
            progress(f"Listing {doc_type}s since {start:%b %Y}", 0.15 + 0.4 * d_i)
        try:
            listing = list(client.paged(path, key, date_start=start.isoformat()))
        except ZohoError as e:
            if doc_type == "creditnote":
                stats["warnings"].append(f"Returns (credit notes) not read: {e}")
                continue
            raise
        known = {
            r["doc_id"]: r["last_modified"]
            for r in conn.execute("SELECT doc_id, last_modified FROM zoho_docs WHERE doc_type = ?", (doc_type,))
        }
        listed = set()
        for n, d in enumerate(listing):
            doc_id = str(d[id_field])
            listed.add(doc_id)
            doc_key = f"{doc_type}:{doc_id}"
            status = (d.get("status") or "").lower()
            modified = d.get("last_modified_time") or d.get("updated_time") or ""
            if status in SKIP_STATUSES:
                conn.execute("DELETE FROM sales_lines WHERE source = 'zoho' AND doc_id = ?", (doc_key,))
            elif doc_id in known and modified and known[doc_id] == modified:
                continue
            elif client.calls >= budget:
                stats["docs_waiting"] += 1
                continue
            else:
                try:
                    detail = client.get(f"{path}/{doc_id}").get(detail_key, {})
                except ZohoNotFound as e:
                    # e.g. some recurring/renewal invoices are listed but can't be opened through the API.
                    # Record it so it's reported, and retried only if Zoho shows it changed.
                    number = d.get(f"{doc_type}_number") or d.get("invoice_number") or doc_id
                    stats["warnings"].append(f"{doc_type.title()} {number} ({d.get('date')}, "
                                             f"{d.get('customer_name')}, total {d.get('total')}) not read: {e}")
                    status = "unreadable"
                    detail = None
                if detail is None:
                    rows = []
                else:
                    rows = doc_lines(detail, doc_type, sign)
                _replace_doc(conn, doc_key, rows)
                stats["docs_fetched"] += 1
                stats["lines"] += len(rows)
            conn.execute(
                "INSERT INTO zoho_docs(doc_type, doc_id, last_modified, status) VALUES (?,?,?,?) "
                "ON CONFLICT(doc_type, doc_id) DO UPDATE SET last_modified = excluded.last_modified, status = excluded.status",
                (doc_type, doc_id, modified, status),
            )
            if n % 25 == 0:
                conn.commit()
                if progress:
                    progress(f"{doc_type.title()}s: {n + 1} of {len(listing)}", 0.15 + 0.4 * d_i + 0.4 * n / max(len(listing), 1))
        # Deleted in Zoho -> remove locally (only within the window we listed).
        gone = [i for i in known if i not in listed]
        for doc_id in gone:
            row = conn.execute(
                "SELECT MIN(date) AS d FROM sales_lines WHERE source='zoho' AND doc_id = ?", (f"{doc_type}:{doc_id}",)
            ).fetchone()
            if row["d"] is None or row["d"] >= start.isoformat():
                conn.execute("DELETE FROM sales_lines WHERE source='zoho' AND doc_id = ?", (f"{doc_type}:{doc_id}",))
                conn.execute("DELETE FROM zoho_docs WHERE doc_type = ? AND doc_id = ?", (doc_type, doc_id))
                stats["docs_removed"] += 1
        conn.commit()

    # Stock costs one call per stock-tracked item, so skip it when Zoho stock isn't used (Garden Crew: Vyapar only).
    if items is not None and db.get_setting(conn, "stock_mode") in ("sum", "zoho"):
        if progress:
            progress("Reading stock", 0.95)
        try:
            stats["stock_items"] = sync_stock(conn, client, progress, budget, items)
        except ZohoError as e:
            stats["warnings"].append(f"Stock not read: {e}")

    from .mapping import refresh_links

    refresh_links(conn)
    stats["categorised"] = apply_categories(conn)
    note = f"{stats['docs_fetched']} documents updated, {stats['stock_items']} stock items"
    if stats["docs_waiting"]:
        note += f", {stats['docs_waiting']} waiting for the next run (daily API limit)"
    conn.execute(
        "INSERT INTO imports(source, kind, rows, date_from, date_to, note) VALUES ('zoho', 'sync', ?, ?, ?, ?)",
        (stats["lines"], start.isoformat(), today.isoformat(), note),
    )
    db.set_setting(conn, "zoho_last_sync", dt.datetime.now().isoformat(timespec="minutes"))
    db.set_setting(conn, "zoho_docs_waiting", stats["docs_waiting"])
    stats["api_calls"] = client.calls
    if progress:
        progress("Done", 1.0)
    return stats
