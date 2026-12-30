import importlib.util
import sys
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
sys.path.insert(0, str(BASE_DIR))

spec = importlib.util.spec_from_file_location("app_mod", BASE_DIR / "app.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

from app import db


def run():
    with db.tx() as conn:
        cols = {
            r["COLUMN_NAME"]
            for r in db.all_(
                conn,
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'prod_lot'",
            )
        }
        if "rejected_qty" not in cols:
            print("Adding prod_lot.rejected_qty...")
            db.run(conn, "ALTER TABLE prod_lot ADD COLUMN rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000 AFTER planned_qty")
        if "wastage_qty" not in cols:
            print("Adding prod_lot.wastage_qty...")
            db.run(conn, "ALTER TABLE prod_lot ADD COLUMN wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000 AFTER rejected_qty")


if __name__ == "__main__":
    run()
