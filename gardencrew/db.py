"""SQLite storage. One file (data/gardencrew.db) holds everything."""
import sqlite3
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    category TEXT,
    grow_weeks REAL,          -- weeks from starting a batch to saleable
    loss_pct REAL,            -- typical % of a batch lost before sale
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- How each system's item maps onto one master product.
-- status: auto (exact name match or brand-new), review (fuzzy, needs a human), confirmed (human said so)
CREATE TABLE IF NOT EXISTS item_links (
    source TEXT NOT NULL,
    item_key TEXT NOT NULL,
    item_name TEXT NOT NULL,
    product_id INTEGER REFERENCES products(id),
    candidate_id INTEGER REFERENCES products(id),
    score REAL,
    status TEXT NOT NULL DEFAULT 'auto',
    PRIMARY KEY (source, item_key)
);

CREATE TABLE IF NOT EXISTS sales_lines (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,          -- zoho | vyapar
    line_key TEXT NOT NULL,
    doc_id TEXT,
    doc_number TEXT,
    doc_type TEXT NOT NULL DEFAULT 'sale',   -- sale | return
    date TEXT NOT NULL,            -- YYYY-MM-DD
    customer TEXT,
    item_key TEXT NOT NULL,
    item_name TEXT NOT NULL,
    qty REAL NOT NULL DEFAULT 0,   -- negative for returns
    rate REAL,
    amount REAL NOT NULL DEFAULT 0, -- before tax; negative for returns
    amount_with_tax REAL,           -- including VAT, when the system gives it (Zoho); Vyapar exports have no VAT
    import_id INTEGER,
    UNIQUE (source, line_key)
);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales_lines(date);
CREATE INDEX IF NOT EXISTS ix_sales_item ON sales_lines(source, item_key);
CREATE INDEX IF NOT EXISTS ix_sales_doc ON sales_lines(source, doc_id);

CREATE TABLE IF NOT EXISTS stock_levels (
    source TEXT NOT NULL,
    item_key TEXT NOT NULL,
    item_name TEXT NOT NULL,
    qty REAL NOT NULL DEFAULT 0,
    value REAL,
    as_of TEXT NOT NULL,
    PRIMARY KEY (source, item_key)
);

CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,            -- sales | stock | sync
    file_name TEXT,
    rows INTEGER,
    date_from TEXT,
    date_to TEXT,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Zoho documents already fetched, so a nightly sync only fetches what changed.
CREATE TABLE IF NOT EXISTS zoho_docs (
    doc_type TEXT NOT NULL,        -- invoice | creditnote
    doc_id TEXT NOT NULL,
    last_modified TEXT,
    status TEXT,
    PRIMARY KEY (doc_type, doc_id)
);

-- Zoho item list (one call per sync). account = the item's sales account in Zoho,
-- e.g. "Imported Plants Sales" / "Nursery Sales" / "Trading Revenue"; used as its category.
CREATE TABLE IF NOT EXISTS zoho_items (
    item_key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    item_type TEXT,               -- inventory (stock tracked) | sales | sales_and_purchases ...
    product_type TEXT,            -- goods | service
    account TEXT,
    purchase_rate REAL,
    status TEXT
);

-- Category per Vyapar item, from Vyapar stock summaries exported per category.
CREATE TABLE IF NOT EXISTS item_categories (
    source TEXT NOT NULL,
    item_key TEXT NOT NULL,
    item_name TEXT NOT NULL,
    category TEXT NOT NULL,
    as_of TEXT,
    PRIMARY KEY (source, item_key)
);

-- Plants currently growing (neither Zoho nor Vyapar knows about these).
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(id),
    qty REAL NOT NULL,
    started_on TEXT NOT NULL,
    ready_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'growing',  -- growing | done
    note TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

DEFAULT_SETTINGS = {
    "stock_mode": "vyapar",       # sum | zoho | vyapar. Garden Crew keeps the correct stock in Vyapar (confirmed 24 Nov 2026)
    "default_grow_weeks": "12",
    "default_loss_pct": "10",
    "cover_weeks": "4",           # weeks of sales a new batch should cover once ready
    "data_start": "2026-04-01",   # ignore everything before this date (both systems)
    # Zoho invoices are VAT-inclusive; Garden Crew analyses Zoho sales with VAT (Vyapar has no VAT).
    "zoho_amounts": "with_vat",   # with_vat | before_vat
    "exclude_categories": "Other Charges",  # not product sales: Zoho's DELIVERY CHARGE item
    "dead_days": "90",
    "low_cover_days": "14",
}


def connect(path=None):
    path = Path(path or config.DB_PATH)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    # Columns added after the first release: add them to existing databases.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sales_lines)")}
    if "amount_with_tax" not in cols:
        conn.execute("ALTER TABLE sales_lines ADD COLUMN amount_with_tax REAL")
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    conn.commit()
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None or row["value"] is None:
        return default if default is not None else DEFAULT_SETTINGS.get(key)
    return row["value"]


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, None if value is None else str(value)),
    )
    conn.commit()


def data_start(conn):
    import datetime as dt

    return dt.date.fromisoformat(get_setting(conn, "data_start"))


def num_setting(conn, key):
    return float(get_setting(conn, key))
