"""
Safe, idempotent migration to create the Job Work Order tables:
- job_work_order
- job_work_order_item
- job_work_order_material
- job_work_issue
- job_work_receipt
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


def _table_exists(conn, name):
    return bool(conn.execute(text(
        "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t"
    ), {"t": name}).scalar())


def run_migration():
    engine = db.init_engine(Config.DATABASE_URL)
    with engine.begin() as conn:
        charset, collation = detect_charset_collation(conn)

        if not _table_exists(conn, "job_work_order"):
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `job_work_order` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `job_no` VARCHAR(60) NOT NULL UNIQUE,
                  `job_date` DATE NOT NULL,
                  `plan_id` INT NOT NULL,
                  `jobworker_id` INT NULL,
                  `branch_id` INT NULL,
                  `status` VARCHAR(20) NOT NULL DEFAULT 'Open',
                  `remarks` VARCHAR(500) NULL,
                  `created_by` INT NULL,
                  `approved_by` INT NULL,
                  `approved_at` DATETIME NULL,
                  `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `ix_jwo_date` (`job_date`),
                  KEY `ix_jwo_plan` (`plan_id`),
                  KEY `ix_jwo_worker` (`jobworker_id`),
                  CONSTRAINT `fk_jwo_plan` FOREIGN KEY (`plan_id`) REFERENCES `prod_plan`(`id`),
                  CONSTRAINT `fk_jwo_worker` FOREIGN KEY (`jobworker_id`) REFERENCES `m_ledger`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_jwo_branch` FOREIGN KEY (`branch_id`) REFERENCES `m_branch`(`id`) ON DELETE SET NULL
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Created job_work_order")

        if not _table_exists(conn, "job_work_order_item"):
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `job_work_order_item` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `job_order_id` INT NOT NULL,
                  `product_id` INT NOT NULL,
                  `process_id` INT NOT NULL,
                  `product_process_id` INT NULL,
                  `qty` DECIMAL(16,3) NOT NULL DEFAULT 1.000,
                  `received_qty` DECIMAL(16,3) NOT NULL DEFAULT 0.000,
                  `uom_id` INT NOT NULL,
                  KEY `ix_jwoi_order` (`job_order_id`),
                  CONSTRAINT `fk_jwoi_order` FOREIGN KEY (`job_order_id`) REFERENCES `job_work_order`(`id`) ON DELETE CASCADE,
                  CONSTRAINT `fk_jwoi_product` FOREIGN KEY (`product_id`) REFERENCES `m_product`(`id`),
                  CONSTRAINT `fk_jwoi_process` FOREIGN KEY (`process_id`) REFERENCES `m_process`(`id`),
                  CONSTRAINT `fk_jwoi_uom` FOREIGN KEY (`uom_id`) REFERENCES `m_uom`(`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Created job_work_order_item")

        if not _table_exists(conn, "job_work_order_material"):
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `job_work_order_material` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `job_order_id` INT NOT NULL,
                  `job_item_id` INT NULL,
                  `product_id` INT NOT NULL,
                  `process_id` INT NOT NULL,
                  `material_id` INT NOT NULL,
                  `godown_id` INT NULL,
                  `required_qty` DECIMAL(16,3) NOT NULL DEFAULT 0.000,
                  `issued_qty` DECIMAL(16,3) NOT NULL DEFAULT 0.000,
                  `uom_id` INT NOT NULL,
                  KEY `ix_jwom_order` (`job_order_id`),
                  KEY `ix_jwom_material` (`material_id`),
                  CONSTRAINT `fk_jwom_order` FOREIGN KEY (`job_order_id`) REFERENCES `job_work_order`(`id`) ON DELETE CASCADE,
                  CONSTRAINT `fk_jwom_item` FOREIGN KEY (`job_item_id`) REFERENCES `job_work_order_item`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_jwom_product` FOREIGN KEY (`product_id`) REFERENCES `m_product`(`id`),
                  CONSTRAINT `fk_jwom_process` FOREIGN KEY (`process_id`) REFERENCES `m_process`(`id`),
                  CONSTRAINT `fk_jwom_material` FOREIGN KEY (`material_id`) REFERENCES `m_product`(`id`),
                  CONSTRAINT `fk_jwom_godown` FOREIGN KEY (`godown_id`) REFERENCES `m_godown`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_jwom_uom` FOREIGN KEY (`uom_id`) REFERENCES `m_uom`(`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Created job_work_order_material")

        if not _table_exists(conn, "job_work_issue"):
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `job_work_issue` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `job_order_id` INT NOT NULL,
                  `job_material_id` INT NULL,
                  `txn_header_id` INT NOT NULL,
                  `txn_item_id` INT NOT NULL,
                  `material_id` INT NOT NULL,
                  `godown_id` INT NOT NULL,
                  `bin_no` VARCHAR(40) NOT NULL DEFAULT '',
                  `barcode` VARCHAR(80) NOT NULL,
                  `batch_no` VARCHAR(80) NULL,
                  `qty` DECIMAL(16,3) NOT NULL,
                  `consumed_qty` DECIMAL(16,3) NOT NULL DEFAULT 0.000,
                  `returned_qty` DECIMAL(16,3) NOT NULL DEFAULT 0.000,
                  `uom_id` INT NOT NULL,
                  `issue_date` DATE NOT NULL,
                  `remarks` VARCHAR(300) NULL,
                  `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `ix_jwi_order` (`job_order_id`),
                  CONSTRAINT `fk_jwi_order` FOREIGN KEY (`job_order_id`) REFERENCES `job_work_order`(`id`) ON DELETE CASCADE,
                  CONSTRAINT `fk_jwi_material_req` FOREIGN KEY (`job_material_id`) REFERENCES `job_work_order_material`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_jwi_hdr` FOREIGN KEY (`txn_header_id`) REFERENCES `txn_header`(`id`),
                  CONSTRAINT `fk_jwi_item` FOREIGN KEY (`txn_item_id`) REFERENCES `txn_item`(`id`),
                  CONSTRAINT `fk_jwi_mat` FOREIGN KEY (`material_id`) REFERENCES `m_product`(`id`),
                  CONSTRAINT `fk_jwi_godown` FOREIGN KEY (`godown_id`) REFERENCES `m_godown`(`id`),
                  CONSTRAINT `fk_jwi_uom` FOREIGN KEY (`uom_id`) REFERENCES `m_uom`(`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Created job_work_issue")

        if not _table_exists(conn, "job_work_receipt"):
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS `job_work_receipt` (
                  `id` INT AUTO_INCREMENT PRIMARY KEY,
                  `job_order_id` INT NOT NULL,
                  `job_item_id` INT NULL,
                  `txn_header_id` INT NOT NULL,
                  `txn_item_id` INT NOT NULL,
                  `product_id` INT NOT NULL,
                  `process_id` INT NULL,
                  `godown_id` INT NOT NULL,
                  `bin_no` VARCHAR(40) NOT NULL DEFAULT '',
                  `barcode` VARCHAR(80) NOT NULL,
                  `batch_no` VARCHAR(80) NULL,
                  `qty` DECIMAL(16,3) NOT NULL,
                  `uom_id` INT NOT NULL,
                  `receipt_date` DATE NOT NULL,
                  `remarks` VARCHAR(300) NULL,
                  `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                  KEY `ix_jwr_order` (`job_order_id`),
                  CONSTRAINT `fk_jwr_order` FOREIGN KEY (`job_order_id`) REFERENCES `job_work_order`(`id`) ON DELETE CASCADE,
                  CONSTRAINT `fk_jwr_jitem` FOREIGN KEY (`job_item_id`) REFERENCES `job_work_order_item`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_jwr_hdr` FOREIGN KEY (`txn_header_id`) REFERENCES `txn_header`(`id`),
                  CONSTRAINT `fk_jwr_item` FOREIGN KEY (`txn_item_id`) REFERENCES `txn_item`(`id`),
                  CONSTRAINT `fk_jwr_prod` FOREIGN KEY (`product_id`) REFERENCES `m_product`(`id`),
                  CONSTRAINT `fk_jwr_proc` FOREIGN KEY (`process_id`) REFERENCES `m_process`(`id`) ON DELETE SET NULL,
                  CONSTRAINT `fk_jwr_godown` FOREIGN KEY (`godown_id`) REFERENCES `m_godown`(`id`),
                  CONSTRAINT `fk_jwr_uom` FOREIGN KEY (`uom_id`) REFERENCES `m_uom`(`id`)
                ) ENGINE=InnoDB DEFAULT CHARSET={charset} COLLATE={collation};
            """))
            print("Created job_work_receipt")


if __name__ == "__main__":
    run_migration()

