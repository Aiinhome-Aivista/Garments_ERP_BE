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
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'prod_plan_order'",
            )
        }
        if "order_item_id" not in cols:
            print("Adding prod_plan_order.order_item_id...")
            db.run(conn, "ALTER TABLE prod_plan_order ADD COLUMN order_item_id INT NULL AFTER order_id")
            db.run(
                conn,
                "ALTER TABLE prod_plan_order ADD CONSTRAINT fk_ppo_order_item "
                "FOREIGN KEY (order_item_id) REFERENCES txn_item(id) ON DELETE SET NULL",
            )
            db.run(conn, "ALTER TABLE prod_plan_order ADD KEY ix_ppo_order_item (order_item_id)")
        if "product_id" not in cols:
            print("Adding prod_plan_order.product_id...")
            db.run(conn, "ALTER TABLE prod_plan_order ADD COLUMN product_id INT NULL AFTER order_item_id")
            db.run(
                conn,
                "ALTER TABLE prod_plan_order ADD CONSTRAINT fk_ppo_product "
                "FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE SET NULL",
            )
        if "planned_qty" not in cols:
            print("Adding prod_plan_order.planned_qty...")
            db.run(
                conn,
                "ALTER TABLE prod_plan_order ADD COLUMN planned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000 AFTER product_id",
            )


if __name__ == "__main__":
    run()
