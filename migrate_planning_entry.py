"""Idempotent migration for Production Planning Entry enhancements."""
from app import db
from app.config import Config


def _has_col(conn, table, col):
    return bool(db.all_(conn, f"SHOW COLUMNS FROM `{table}` LIKE :c", c=col))


def _has_index(conn, table, idx):
    return bool(db.all_(conn, f"SHOW INDEX FROM `{table}` WHERE Key_name=:k", k=idx))


def migrate():
    db.init_engine(Config.DATABASE_URL)
    stmts = [
        ("prod_plan", "idempotency_key", "ALTER TABLE prod_plan ADD COLUMN idempotency_key VARCHAR(64) NULL UNIQUE"),
        ("prod_plan_order", "pending_qty_at_plan_time", "ALTER TABLE prod_plan_order ADD COLUMN pending_qty_at_plan_time DECIMAL(16,3) NOT NULL DEFAULT 0.000"),
        ("prod_plan_fg", "planned_produce_qty", "ALTER TABLE prod_plan_fg ADD COLUMN planned_produce_qty DECIMAL(16,3) NULL"),
        ("prod_plan_fg", "excess_free_qty", "ALTER TABLE prod_plan_fg ADD COLUMN excess_free_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000"),
        ("prod_plan_material", "total_stock", "ALTER TABLE prod_plan_material ADD COLUMN total_stock DECIMAL(16,3) NOT NULL DEFAULT 0.000"),
        ("prod_plan_material", "blocked_qty", "ALTER TABLE prod_plan_material ADD COLUMN blocked_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000"),
        ("prod_plan_material", "override_pr_qty", "ALTER TABLE prod_plan_material ADD COLUMN override_pr_qty DECIMAL(16,3) NULL"),
        ("prod_lot", "order_tagged_qty", "ALTER TABLE prod_lot ADD COLUMN order_tagged_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000"),
        ("prod_lot", "free_stock_qty", "ALTER TABLE prod_lot ADD COLUMN free_stock_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000"),
        ("stock_ledger", "plan_id", "ALTER TABLE stock_ledger ADD COLUMN plan_id INT NULL"),
        ("stock_ledger", "allocation_tag", "ALTER TABLE stock_ledger ADD COLUMN allocation_tag VARCHAR(20) NULL"),
    ]
    with db.tx() as conn:
        for table, col, ddl in stmts:
            if not _has_col(conn, table, col):
                db.run(conn, ddl)
                print(f"Added {table}.{col}")
        if not _has_index(conn, "stock_ledger", "ix_stock_plan"):
            db.run(conn, "ALTER TABLE stock_ledger ADD KEY ix_stock_plan (plan_id)")
            print("Added index ix_stock_plan on stock_ledger")
    print("Migration complete.")


if __name__ == "__main__":
    migrate()

