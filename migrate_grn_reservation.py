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
        exists = db.scalar(
            conn,
            "SELECT COUNT(*) FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='stock_reservation' AND COLUMN_NAME='grn_item_id'",
        )
        if exists:
            print("stock_reservation.grn_item_id already exists.")
            return
        db.run(
            conn,
            "ALTER TABLE stock_reservation ADD COLUMN grn_item_id INT NULL, "
            "ADD UNIQUE KEY uq_res_grn_item (grn_item_id), "
            "ADD CONSTRAINT fk_res_grn_item FOREIGN KEY (grn_item_id) REFERENCES txn_item(id)",
        )
        print("Added GRN line tracking to stock reservations.")


if __name__ == "__main__":
    run()
