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
            CREATE TABLE IF NOT EXISTS prod_lot_consumption (
              id INT AUTO_INCREMENT PRIMARY KEY,
              lot_id INT NOT NULL,
              issue_header_id INT NOT NULL,
              issue_item_id INT NOT NULL,
              product_id INT NOT NULL,
              consumed_qty DECIMAL(16,3) NOT NULL,
              consumption_date DATE NOT NULL,
              remarks VARCHAR(500) NULL,
              created_by INT NULL,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              KEY ix_plc_lot (lot_id),
              KEY ix_plc_issue_item (issue_item_id),
              FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
              FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
              FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
              FOREIGN KEY (product_id) REFERENCES m_product(id)
            ) ENGINE=InnoDB
            """,
        )
        db.run(
            conn,
            """
            CREATE TABLE IF NOT EXISTS prod_lot_return (
              id INT AUTO_INCREMENT PRIMARY KEY,
              lot_id INT NOT NULL,
              issue_header_id INT NOT NULL,
              issue_item_id INT NOT NULL,
              txn_header_id INT NOT NULL,
              txn_item_id INT NOT NULL,
              product_id INT NOT NULL,
              godown_id INT NOT NULL,
              bin_no VARCHAR(40) NOT NULL DEFAULT '',
              barcode VARCHAR(60) NOT NULL,
              batch_no VARCHAR(60) NULL,
              qty DECIMAL(16,3) NOT NULL,
              uom_id INT NOT NULL,
              return_date DATE NOT NULL,
              remarks VARCHAR(500) NULL,
              created_by INT NULL,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              KEY ix_plr_lot (lot_id),
              KEY ix_plr_issue_item (issue_item_id),
              FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
              FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
              FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
              FOREIGN KEY (txn_header_id) REFERENCES txn_header(id),
              FOREIGN KEY (txn_item_id) REFERENCES txn_item(id),
              FOREIGN KEY (product_id) REFERENCES m_product(id),
              FOREIGN KEY (godown_id) REFERENCES m_godown(id),
              FOREIGN KEY (uom_id) REFERENCES m_uom(id)
            ) ENGINE=InnoDB
            """,
        )
        print("prod_lot_consumption and prod_lot_return tables ensured.")


if __name__ == "__main__":
    run()
