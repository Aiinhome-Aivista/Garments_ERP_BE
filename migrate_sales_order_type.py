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
        has_col = db.scalar(
            conn,
            "SELECT COUNT(*) FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'txn_header' AND COLUMN_NAME = 'order_type'",
        )
        if not has_col:
            print("Adding txn_header.order_type...")
            db.run(
                conn,
                "ALTER TABLE txn_header ADD COLUMN order_type VARCHAR(20) NOT NULL DEFAULT 'Customer Order' AFTER doc_type",
            )
        else:
            print("txn_header.order_type already exists.")


if __name__ == "__main__":
    run()
