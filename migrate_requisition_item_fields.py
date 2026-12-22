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
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'requisition_item'",
            )
        }
        if "godown_id" not in cols:
            print("Adding requisition_item.godown_id...")
            db.run(conn, "ALTER TABLE requisition_item ADD COLUMN godown_id INT NULL AFTER qty")
            db.run(
                conn,
                "ALTER TABLE requisition_item ADD CONSTRAINT fk_ri_godown "
                "FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE SET NULL",
            )
        if "required_date" not in cols:
            print("Adding requisition_item.required_date...")
            db.run(conn, "ALTER TABLE requisition_item ADD COLUMN required_date DATE NULL AFTER godown_id")


if __name__ == "__main__":
    run()
