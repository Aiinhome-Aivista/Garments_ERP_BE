"""
Safe, idempotent migration to create `sample_material_issue` table for Sampling Material Issue.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))

from sqlalchemy import text
from app import db
from app.config import Config


def detect_charset_collation(conn, reference_table="sample_order"):
    row = conn.execute(text("""
        SELECT ccsa.CHARACTER_SET_NAME AS charset_name, t.TABLE_COLLATION AS collation_name
        FROM INFORMATION_SCHEMA.TABLES t
        JOIN INFORMATION_SCHEMA.COLLATION_CHARACTER_SET_APPLICABILITY ccsa
          ON ccsa.COLLATION_NAME = t.TABLE_COLLATION
        WHERE t.TABLE_SCHEMA = DATABASE() AND t.TABLE_NAME = :t
    """), {"t": reference_table}).mappings().first()
    charset, collation = row["charset_name"], row["collation_name"]
    if not re.match(r"^[A-Za-z0-9_]+$", charset) or not re.match(r"^[A-Za-z0-9_]+$", collation):
        raise RuntimeError(f"Unsafe charset/collation: {charset} / {collation}")
    return charset, collation


def run_migration():
    engine = db.init_engine(Config.DATABASE_URL)
    with engine.begin() as conn:
        charset, collation = detect_charset_collation(conn)
        exists = conn.execute(text(
            "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sample_material_issue'"
        )).scalar()
        if not exists:
            print(f"Creating table sample_material_issue (charset={charset}, collation={collation})...")
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `sample_material_issue` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `sample_id` INT NOT NULL,
                  `txn_header_id` INT NOT NULL,
                  `txn_item_id` INT NOT NULL,
                  `material_id` INT NOT NULL,
                  `godown_id` INT NOT NULL,
                  `bin_no` VARCHAR(40) NULL,
                  `barcode` VARCHAR(40) NOT NULL,
                  `batch_no` VARCHAR(60) NULL,
                  `qty` DECIMAL(16,3) NOT NULL,
                  `uom_id` INT NOT NULL,
                  `issue_date` DATE NOT NULL,
                  `remarks` VARCHAR(255) NULL,
                  `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `ix_smi_sample` (`sample_id`),
                  KEY `ix_smi_hdr` (`txn_header_id`),
                  CONSTRAINT `fk_smi_sample` FOREIGN KEY (`sample_id`) REFERENCES `sample_order`(`id`) ON DELETE RESTRICT,
                  CONSTRAINT `fk_smi_hdr` FOREIGN KEY (`txn_header_id`) REFERENCES `txn_header`(`id`) ON DELETE RESTRICT,
                  CONSTRAINT `fk_smi_item` FOREIGN KEY (`txn_item_id`) REFERENCES `txn_item`(`id`) ON DELETE RESTRICT,
                  CONSTRAINT `fk_smi_mat` FOREIGN KEY (`material_id`) REFERENCES `m_product`(`id`) ON DELETE RESTRICT,
                  CONSTRAINT `fk_smi_godown` FOREIGN KEY (`godown_id`) REFERENCES `m_godown`(`id`) ON DELETE RESTRICT,
                  CONSTRAINT `fk_smi_uom` FOREIGN KEY (`uom_id`) REFERENCES `m_uom`(`id`) ON DELETE RESTRICT
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Table sample_material_issue created.")
        else:
            print("Table sample_material_issue already exists.")


if __name__ == "__main__":
    run_migration()
