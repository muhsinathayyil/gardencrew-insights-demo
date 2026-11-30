"""Create data/demo.db with made-up data (used by run_demo.bat)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("GC_DB_PATH", str(ROOT / "data" / "demo.db"))

from gardencrew import config, db, sample  # noqa: E402

if __name__ == "__main__":
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    conn = db.connect()
    sample.load_demo(conn, ROOT / "data" / "demo_files")
    print("Demo data ready:", config.DB_PATH)
