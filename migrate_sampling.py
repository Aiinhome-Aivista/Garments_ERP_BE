"""
Safe, idempotent migration to create the `sample_order` table for Sampling Order creation & listing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))

from sqlalchemy import text
from app import db
from app.config import Config


def detect_charset_collation(conn, reference_table="prod_plan"):
    row = conn.execute(text("""
        SELECT ccsa.CHARACTER_SET_NAME AS charset_name, t.TABLE_COLLATION AS collation_name
        FROM INFORMATION_SCHEMA.TABLES t
        JOIN INFORMATION_SCHEMA.COLLATION_CHARACTER_SET_APPLICABILITY ccsa
          ON ccsa.COLLATION_NAME = t.TABLE_COLLATION
        WHERE t.TABLE_SCHEMA = DATABASE() AND t.TABLE_NAME = :t
    """), {"t": reference_table}).mappings().first()
    if not row:
        row = conn.execute(text("""
            SELECT DEFAULT_CHARACTER_SET_NAME AS charset_name, DEFAULT_COLLATION_NAME AS collation_name
            FROM INFORMATION_SCHEMA.SCHEMATA
            WHERE SCHEMA_NAME = DATABASE()
        """)).mappings().first()
    charset, collation = row["charset_name"], row["collation_name"]
    if not re.match(r"^[A-Za-z0-9_]+$", charset) or not re.match(r"^[A-Za-z0-9_]+$", collation):
        raise RuntimeError(f"Unsafe charset/collation: {charset} / {collation}")
    return charset, collation


def run_migration():
    engine = db.init_engine(Config.DATABASE_URL)
    with engine.begin() as conn:
        charset, collation = detect_charset_collation(conn)
        exists = conn.execute(text(
            "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sample_order'"
        )).scalar()
        if not exists:
            print(f"Creating table sample_order (charset={charset}, collation={collation})...")
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `sample_order` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `sample_no` VARCHAR(60) NOT NULL UNIQUE,
                  `sample_date` DATE NOT NULL,
                  `branch_id` INT NULL,
                  `designer_id` INT NULL,
                  `sample_name` VARCHAR(150) NOT NULL,
                  `design_no` VARCHAR(80) NULL,
                  `target_qty` DECIMAL(16,3) NOT NULL DEFAULT 1.000,
                  `uom_id` INT NULL,
                  `status` VARCHAR(20) NOT NULL DEFAULT 'Open',
                  `remarks` VARCHAR(500) NULL,
                  `created_by` INT NULL,
                  `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `ix_sample_date` (`sample_date`),
                  KEY `ix_sample_designer` (`designer_id`),
                  CONSTRAINT `fk_sample_branch` FOREIGN KEY (`branch_id`) REFERENCES `m_branch`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_sample_designer` FOREIGN KEY (`designer_id`) REFERENCES `m_ledger`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_sample_uom` FOREIGN KEY (`uom_id`) REFERENCES `m_uom`(`id`) ON DELETE SET NULL
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Table sample_order created.")
        else:
            print("Table sample_order already exists.")


if __name__ == "__main__":
    run_migration()
