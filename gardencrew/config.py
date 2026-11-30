"""Settings loaded from the .env file next to the app (never commit .env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
load_dotenv(ENV_PATH)

ASSETS = ROOT / "assets"
LOGO = ASSETS / "logo.png"            # full Garden Crew logo, transparent background
LOGO_ICON = ASSETS / "logo_icon.png"  # tree mark only (browser tab, collapsed sidebar)
LOGO_FLAT = ASSETS / "logo_flat.png"  # logo on white (PDF / Excel)
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = Path(os.getenv("GC_DB_PATH", str(DATA_DIR / "gardencrew.db")))

# Zoho Books (US data centre by default; the account lives on books.zoho.com)
ZOHO_ACCOUNTS_URL = os.getenv("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.com")
ZOHO_API_BASE = os.getenv("ZOHO_API_BASE", "https://www.zohoapis.com/books/v3")
ZOHO_SCOPES = "ZohoBooks.invoices.READ,ZohoBooks.creditnotes.READ,ZohoBooks.settings.READ,ZohoBooks.contacts.READ"


def zoho_credentials():
    """Read at call time so a freshly written .env is picked up."""
    load_dotenv(ENV_PATH, override=True)
    return {
        "client_id": os.getenv("ZOHO_CLIENT_ID", "").strip(),
        "client_secret": os.getenv("ZOHO_CLIENT_SECRET", "").strip(),
        "refresh_token": os.getenv("ZOHO_REFRESH_TOKEN", "").strip(),
        "org_id": os.getenv("ZOHO_ORG_ID", "").strip(),
    }


def app_password():
    return os.getenv("APP_PASSWORD", "").strip()
