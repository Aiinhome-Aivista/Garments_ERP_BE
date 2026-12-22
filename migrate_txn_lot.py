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
        tables = db.scalar(
            conn,
            "SELECT COUNT(*) FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ('txn_header', 'prod_lot') "
            "AND TABLE_TYPE = 'BASE TABLE'",
        )
        if tables != 2:
            raise RuntimeError("Both txn_header and prod_lot must exist before running this migration.")

        column = db.one(
            conn,
            "SELECT IS_NULLABLE AS is_nullable FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'txn_header' AND COLUMN_NAME = 'lot_id'",
        )
        if column:
            if column["is_nullable"] != "YES":
                raise RuntimeError("txn_header.lot_id must be nullable before adding the LOT foreign key.")

            constraints = db.all_(
                conn,
                """
                SELECT k.CONSTRAINT_NAME AS name,
                       (k.REFERENCED_TABLE_SCHEMA = DATABASE()
                        AND k.REFERENCED_TABLE_NAME = 'prod_lot'
                        AND k.REFERENCED_COLUMN_NAME = 'id'
                        AND r.DELETE_RULE = 'SET NULL'
                        AND NOT EXISTS (
                            SELECT 1 FROM information_schema.KEY_COLUMN_USAGE sibling
                            WHERE sibling.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA
                              AND sibling.TABLE_NAME = k.TABLE_NAME
                              AND sibling.CONSTRAINT_NAME = k.CONSTRAINT_NAME
                              AND sibling.ORDINAL_POSITION <> k.ORDINAL_POSITION
                        )) AS matches_lot_fk
                FROM information_schema.KEY_COLUMN_USAGE k
                JOIN information_schema.REFERENTIAL_CONSTRAINTS r
                  ON r.CONSTRAINT_SCHEMA = k.CONSTRAINT_SCHEMA
                 AND r.TABLE_NAME = k.TABLE_NAME
                 AND r.CONSTRAINT_NAME = k.CONSTRAINT_NAME
                WHERE k.TABLE_SCHEMA = DATABASE() AND k.TABLE_NAME = 'txn_header'
                  AND k.COLUMN_NAME = 'lot_id'
                """,
            )
            incompatible = [c["name"] for c in constraints if not c["matches_lot_fk"]]
            if incompatible:
                raise RuntimeError("Review incompatible foreign keys on txn_header.lot_id: " + ", ".join(incompatible))
            if constraints:
                print("txn_header.lot_id already has the LOT foreign key.")
                return

            invalid = db.all_(
                conn,
                "SELECT h.id AS voucher_id, h.lot_id FROM txn_header h "
                "LEFT JOIN prod_lot l ON l.id = h.lot_id "
                "WHERE h.lot_id IS NOT NULL AND l.id IS NULL ORDER BY h.id LIMIT 10",
            )
            if invalid:
                examples = ", ".join(f"{r['voucher_id']} → {r['lot_id']}" for r in invalid)
                raise RuntimeError(f"Invalid LOT references in txn_header (voucher ID → LOT ID): {examples}")

        if not db.scalar(conn, "SELECT @@SESSION.foreign_key_checks"):
            raise RuntimeError("Enable foreign_key_checks before adding the LOT foreign key.")

        # Keep the new column and constraint in a single DDL statement when both are missing.
        add_column = "" if column else "ADD COLUMN lot_id INT NULL AFTER packing_list_id, "
        db.run(
            conn,
            f"ALTER TABLE txn_header {add_column}ADD CONSTRAINT fk_hdr_lot "
            "FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE SET NULL",
        )
        print("Added the LOT foreign key on txn_header.lot_id.")


if __name__ == "__main__":
    run()
