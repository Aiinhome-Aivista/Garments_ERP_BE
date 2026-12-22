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
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'm_branch' AND COLUMN_NAME = 'default_party_id'",
        )
        if not has_col:
            print("Adding m_branch.default_party_id...")
            db.run(
                conn,
                "ALTER TABLE m_branch ADD COLUMN default_party_id INT NULL AFTER email",
            )
            db.run(
                conn,
                "ALTER TABLE m_branch ADD CONSTRAINT fk_branch_default_party "
                "FOREIGN KEY (default_party_id) REFERENCES m_ledger(id) ON DELETE SET NULL",
            )
        else:
            print("m_branch.default_party_id already exists.")


if __name__ == "__main__":
    run()
