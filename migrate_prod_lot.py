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
        db.run(
            conn,
            """
            CREATE TABLE IF NOT EXISTS prod_lot (
              id INT AUTO_INCREMENT PRIMARY KEY,
              lot_no VARCHAR(60) NOT NULL UNIQUE,
              plan_id INT NOT NULL,
              plan_fg_id INT NOT NULL,
              product_id INT NOT NULL,
              planned_qty DECIMAL(16,3) NOT NULL,
              status VARCHAR(20) NOT NULL DEFAULT 'Open',
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              UNIQUE KEY uq_plan_fg_lot (plan_id, product_id),
              KEY ix_lot_plan (plan_id),
              FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
              FOREIGN KEY (plan_fg_id) REFERENCES prod_plan_fg(id) ON DELETE CASCADE,
              FOREIGN KEY (product_id) REFERENCES m_product(id)
            ) ENGINE=InnoDB
            """,
        )
        print("prod_lot table ensured.")


if __name__ == "__main__":
    run()
