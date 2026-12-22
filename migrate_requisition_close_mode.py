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
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'requisition' AND COLUMN_NAME = 'close_mode'",
        )
        if not has_col:
            print("Adding requisition.close_mode...")
            db.run(conn, "ALTER TABLE requisition ADD COLUMN close_mode VARCHAR(10) NULL AFTER status")
        else:
            print("requisition.close_mode already exists.")


if __name__ == "__main__":
    run()
