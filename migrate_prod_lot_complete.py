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
        if "parent_lot_id" not in cols:
            print("Adding prod_lot.parent_lot_id...")
            db.run(conn, "ALTER TABLE prod_lot ADD COLUMN parent_lot_id INT NULL AFTER plan_fg_id")
            db.run(
                conn,
                "ALTER TABLE prod_lot ADD CONSTRAINT fk_lot_parent "
                "FOREIGN KEY (parent_lot_id) REFERENCES prod_lot(id) ON DELETE SET NULL",
            )
        if "rework_qty" not in cols:
            print("Adding prod_lot.rework_qty...")
            db.run(conn, "ALTER TABLE prod_lot ADD COLUMN rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000 AFTER rejected_qty")

        has_uq = db.scalar(
            conn,
            "SELECT COUNT(*) FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'prod_lot' AND INDEX_NAME = 'uq_plan_fg_lot'",
        )
        if has_uq:
            print("Dropping uq_plan_fg_lot to allow LOT splitting...")
            db.run(conn, "ALTER TABLE prod_lot DROP INDEX uq_plan_fg_lot")

        db.run(
            conn,
            """
            CREATE TABLE IF NOT EXISTS prod_lot_process (
              id INT AUTO_INCREMENT PRIMARY KEY,
              lot_id INT NOT NULL,
              process_id INT NOT NULL,
              seq INT NOT NULL DEFAULT 1,
              worker_id INT NULL,
              assigned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              completed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              wip_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              status VARCHAR(20) NOT NULL DEFAULT 'Pending',
              started_at DATETIME NULL,
              completed_at DATETIME NULL,
              remarks VARCHAR(500) NULL,
              KEY ix_plp_lot (lot_id),
              FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
              FOREIGN KEY (process_id) REFERENCES m_process(id),
              FOREIGN KEY (worker_id) REFERENCES m_ledger(id) ON DELETE SET NULL
            ) ENGINE=InnoDB
            """,
        )

        db.run(
            conn,
            """
            CREATE TABLE IF NOT EXISTS prod_lot_qc (
              id INT AUTO_INCREMENT PRIMARY KEY,
              lot_id INT NOT NULL,
              qc_date DATE NOT NULL,
              inspected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              passed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
              status VARCHAR(20) NOT NULL DEFAULT 'Passed',
              inspector_id INT NULL,
              remarks VARCHAR(500) NULL,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              KEY ix_plq_lot (lot_id),
              FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE
            ) ENGINE=InnoDB
            """,
        )
        print("LOT complete migration finished.")


if __name__ == "__main__":
    run()
