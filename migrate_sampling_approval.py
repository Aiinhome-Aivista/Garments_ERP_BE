"""
Safe, idempotent migration to add approval columns (approved_by, approved_at) to sample_order.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from sqlalchemy import text
from app import db
from app.config import Config


def run_migration():
    engine = db.init_engine(Config.DATABASE_URL)
    with engine.begin() as conn:
        for col, ddl in [
            ("approved_by", "ALTER TABLE `sample_order` ADD COLUMN `approved_by` INT NULL AFTER `created_by`"),
            ("approved_at", "ALTER TABLE `sample_order` ADD COLUMN `approved_at` DATETIME NULL AFTER `approved_by`"),
        ]:
            exists = conn.execute(text(
                "SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = 'sample_order' AND COLUMN_NAME = :c"
            ), {"c": col}).scalar()
            if not exists:
                print(f"Adding sample_order.{col}...")
                conn.execute(text(ddl))
            else:
                print(f"sample_order.{col} already exists.")


if __name__ == "__main__":
    run_migration()
