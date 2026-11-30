"""Garden Crew Insights, public demo with made-up data: `streamlit run app.py`."""
import os
from pathlib import Path

import streamlit as st

# Always run on the demo database; build it from the made-up data if it isn't there yet.
_ROOT = Path(__file__).resolve().parent
os.environ.setdefault("GC_DB_PATH", str(_ROOT / "data" / "demo.db"))

from gardencrew import config  # noqa: E402

if not config.DB_PATH.exists():
    from gardencrew import db, sample  # noqa: E402

    with st.spinner("Preparing the demo data…"):
        sample.load_demo(db.connect(), _ROOT / "data" / "demo_files")

st.set_page_config(page_title="Garden Crew Insights",
                   page_icon=str(config.LOGO_ICON) if config.LOGO_ICON.exists() else "🌿", layout="wide")
if config.LOGO.exists():
    # st.logo is capped at a small height, so it gets the tree mark; the full logo goes at the top of the sidebar.
    st.logo(str(config.LOGO_ICON), size="large")
    st.sidebar.image(str(config.LOGO), width=170)

from gardencrew import ui  # noqa: E402

ui.require_login()

pages = {
    "Insights": [
        st.Page("views/overview.py", title="Dashboard", icon="📊", default=True),
        st.Page("views/analysis.py", title="Sales analysis", icon="📑", url_path="analysis"),
        st.Page("views/products.py", title="Products", icon="🪴"),
        st.Page("views/stock.py", title="Stock health", icon="📦"),
        st.Page("views/forecast.py", title="Forecast & production", icon="🌱"),
        st.Page("views/report.py", title="Monthly report", icon="📄"),
    ],
    "Setup": [
        st.Page("views/matching.py", title="Product matching", icon="🔗", url_path="matching"),
        st.Page("views/settings.py", title="Plants & settings", icon="⚙️"),
    ],
}
st.sidebar.markdown("**Garden Crew Insights**")
st.navigation(pages).run()
