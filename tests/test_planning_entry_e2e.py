"""Unit/Integration tests for Production Planning Entry enhancements.

Uses Flask test_client against the configured MySQL DB and rolls back / cleans up
all created test records in a finally block so the live database stays clean.
Run: .\\venv\\Scripts\\python.exe tests\\test_planning_entry_e2e.py
"""
import importlib.util
import os
import sys
import uuid

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("erp_app", os.path.join(ROOT, "app.py"))
app_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app_mod)
from app import db  # noqa: E402

flask_app = app_mod.app
cl = flask_app.test_client()


def run_tests():
    tag = uuid.uuid4().hex[:8].upper()
    created_headers = []
    created_plans = []
    created_products = []
    created_ledgers = []
    created_processes = []
    created_cats = []

    with db.tx() as conn:
        user_id = db.scalar(conn, "SELECT id FROM app_user WHERE username='admin' LIMIT 1")
        if not user_id:
            user_id = db.scalar(conn, "SELECT id FROM app_user ORDER BY id LIMIT 1")
        uom_id = db.scalar(conn, "SELECT id FROM m_uom ORDER BY id LIMIT 1")
        branch_id = db.scalar(conn, "SELECT id FROM m_branch ORDER BY id LIMIT 1")
        godown_id = db.scalar(conn, "SELECT id FROM m_godown ORDER BY id LIMIT 1")
        so_tt = db.scalar(conn, "SELECT id FROM m_txn_type WHERE txn_kind='Sales order' AND active=1 ORDER BY id LIMIT 1")
        plan_tt = db.scalar(conn, "SELECT id FROM m_txn_type WHERE txn_kind='Production Plan' AND active=1 ORDER BY id LIMIT 1")
        req_tt = db.scalar(conn, "SELECT id FROM m_txn_type WHERE txn_kind='Requisition' AND active=1 ORDER BY id LIMIT 1")
        assert uom_id and godown_id and so_tt and plan_tt and req_tt, "Missing baseline masters/txn_types"

    from controllers.auth_controller import make_token
    with db.tx() as conn:
        u = db.one(conn, "SELECT * FROM app_user WHERE id=:i", i=user_id)
    with flask_app.app_context():
        tok = make_token(u)
    H = {"Authorization": f"Bearer {tok}"}

    def call(method, url, body=None, ok=(200, 201)):
        r = getattr(cl, method)(url, json=body, headers=H)
        if r.status_code not in ok:
            raise AssertionError(f"{method.upper()} {url} -> {r.status_code}: {r.get_data(as_text=True)}")
        return r.get_json()

    try:
        with db.tx() as conn:
            cat_id = db.insert(conn, "m_product_category", {"name": f"TEST_CAT_{tag}"})
            created_cats.append(cat_id)
            proc_id = db.insert(conn, "m_process", {"name": f"TEST_PROC_{tag}"})
            created_processes.append(proc_id)
            cust_id = db.insert(conn, "m_ledger", {"name": f"TEST_CUST_{tag}", "ledger_type": "Customer"})
            created_ledgers.append(cust_id)

            # RM1 (cotton cloth), FG1 (shirt), FG2 (trouser), FG_NOBOM (no BOM)
            rm1 = db.insert(conn, "m_product", {
                "name": f"TEST_RM_{tag}", "item_name": f"TEST_RM_{tag}",
                "category_id": cat_id, "uom_id": uom_id,
            })
            fg1 = db.insert(conn, "m_product", {
                "name": f"TEST_FG1_{tag}", "item_name": f"TEST_FG1_{tag}",
                "category_id": cat_id, "uom_id": uom_id,
            })
            fg2 = db.insert(conn, "m_product", {
                "name": f"TEST_FG2_{tag}", "item_name": f"TEST_FG2_{tag}",
                "category_id": cat_id, "uom_id": uom_id,
            })
            fg_nobom = db.insert(conn, "m_product", {
                "name": f"TEST_NOBOM_{tag}", "item_name": f"TEST_NOBOM_{tag}",
                "category_id": cat_id, "uom_id": uom_id,
            })
            created_products.extend([rm1, fg1, fg2, fg_nobom])

            # BOM: FG1 needs 1 RM1/unit, FG2 needs 2 RM1/unit
            pp1 = db.insert(conn, "m_product_process", {"product_id": fg1, "seq": 1, "process_id": proc_id, "out_status": "FP"})
            db.insert(conn, "m_product_process_material", {
                "product_process_id": pp1, "material_id": rm1, "qty_per_unit": 1, "uom_id": uom_id, "seq": 1,
            })
            pp2 = db.insert(conn, "m_product_process", {"product_id": fg2, "seq": 1, "process_id": proc_id, "out_status": "FP"})
            db.insert(conn, "m_product_process_material", {
                "product_process_id": pp2, "material_id": rm1, "qty_per_unit": 2, "uom_id": uom_id, "seq": 1,
            })

            # Seed RM1 stock: 200 in hand
            so1 = db.insert(conn, "txn_header", {
                "doc_type": "sales_order", "txn_type_id": so_tt, "branch_id": branch_id, "voucher_no": f"TSO1-{tag}",
                "voucher_date": "2026-12-22", "party_id": cust_id, "approval_status": "Approved", "created_by": user_id,
            })
            created_headers.append(so1)
            so1_i1 = db.insert(conn, "txn_item", {"header_id": so1, "line_no": 1, "product_id": fg1, "qty": 100})
            so1_i2 = db.insert(conn, "txn_item", {"header_id": so1, "line_no": 2, "product_id": fg_nobom, "qty": 10})

            so2 = db.insert(conn, "txn_header", {
                "doc_type": "sales_order", "txn_type_id": so_tt, "branch_id": branch_id, "voucher_no": f"TSO2-{tag}",
                "voucher_date": "2026-12-22", "party_id": cust_id, "approval_status": "Approved", "created_by": user_id,
            })
            created_headers.append(so2)
            so2_i1 = db.insert(conn, "txn_item", {"header_id": so2, "line_no": 1, "product_id": fg2, "qty": 50})

            # Stock ledger entry for RM1 = 200
            db.insert(conn, "stock_ledger", {
                "header_id": so1, "item_id": so1_i1, "txn_date": "2026-12-22",
                "product_id": rm1, "barcode": f"BC-{tag}", "godown_id": godown_id, "bin_no": "A1", "qty": 200,
            })

        # 1. Missing BOM check
        res_nobom = call("post", "/api/planning/analyze", {
            "order_ids": [so1], "item_ids": [so1_i2], "items": [{"order_item_id": so1_i2, "planned_qty": 10}],
        })
        assert len(res_nobom["no_bom"]) == 1, res_nobom
        print("1. Missing BOM surfaced:", res_nobom["no_bom"])

        # 2. Multi-SO partial selection + FG override (FG1 100 -> 150) + RM aggregation (150*1 + 50*2 = 250)
        res = call("post", "/api/planning/analyze", {
            "order_ids": [so1, so2],
            "item_ids": [so1_i1, so2_i1],
            "items": [{"order_item_id": so1_i1, "planned_qty": 100}, {"order_item_id": so2_i1, "planned_qty": 50}],
            "fg_overrides": {str(fg1): 150},
        })
        fg1_row = next(x for x in res["fg"] if x["product_id"] == fg1)
        assert fg1_row["planned_produce_qty"] == 150.0
        assert fg1_row["order_tagged_qty"] == 100.0
        assert fg1_row["excess_free_qty"] == 50.0
        rm_row = next(x for x in res["materials"] if x["product_id"] == rm1)
        assert rm_row["required_qty"] == 250.0
        assert rm_row["total_stock"] == 200.0
        assert rm_row["blocked_qty"] == 0.0
        assert rm_row["free_stock"] == 200.0
        assert rm_row["suggested_requisition_qty"] == 50.0
        print("2. Multi-SO + FG override + RM aggregation + stock breakdown passed")

        # 3. Draft save -> Execute -> Idempotent replay
        draft = call("post", "/api/planning", {
            "order_ids": [so1, so2],
            "item_ids": [so1_i1, so2_i1],
            "items": [{"order_item_id": so1_i1, "planned_qty": 100}, {"order_item_id": so2_i1, "planned_qty": 50}],
            "fg_overrides": {str(fg1): 150},
            "material_overrides": {str(rm1): 75},
            "status": "Draft",
            "idempotency_key": f"idem-{tag}",
        })
        created_plans.append(draft["id"])
        assert draft["status"] == "Draft" and draft["requisition_no"] is None

        # Idempotent replay on Draft
        replay = call("post", "/api/planning", {
            "order_ids": [so1, so2],
            "item_ids": [so1_i1, so2_i1],
            "items": [{"order_item_id": so1_i1, "planned_qty": 100}, {"order_item_id": so2_i1, "planned_qty": 50}],
            "status": "Draft",
            "idempotency_key": f"idem-{tag}",
        })
        assert replay["id"] == draft["id"] and replay.get("idempotent_replay") is True

        # Execute Draft -> Accepted + PR (75) + Stock Reservation (200) + LOTs (100 order + 50 free)
        exec_res = call("post", f"/api/planning/{draft['id']}/execute")
        assert exec_res["status"] == "Accepted" and exec_res["requisition_no"]
        lot_fg1 = next(l for l in exec_res["lots"] if l["product_id"] == fg1)
        assert lot_fg1["planned_qty"] == 150.0 and lot_fg1["order_tagged_qty"] == 100.0 and lot_fg1["free_stock_qty"] == 50.0
        print("3. Draft -> Execute + Consolidated PR + LOT tagging + Idempotency passed")

        # 4. Pending queue check: so1_i1 and so2_i1 should now be gone, only so1_i2 remains on SO1
        open_res = call("get", f"/api/planning/open-orders?order_no=TSO1-{tag}")
        assert len(open_res["rows"]) == 1
        rem_items = [it for it in open_res["rows"][0]["items"] if it["balance_qty"] > 0]
        assert len(rem_items) == 1 and rem_items[0]["order_item_id"] == so1_i2
        print("4. Pending queue after execution passed")

        # 5. Cancel plan releases stock reservation & cancels PR
        call("post", f"/api/planning/{draft['id']}/cancel")
        with db.tx() as conn:
            active_res = db.scalar(conn, "SELECT COALESCE(SUM(qty),0) FROM stock_reservation WHERE plan_id=:p AND active=1", p=draft["id"])
            assert float(active_res) == 0.0
        print("5. Cancel plan released stock blocks passed")
        print("\nALL PRODUCTION PLANNING ENTRY TESTS PASSED!")

    finally:
        with db.tx() as conn:
            for pid in created_plans:
                req_id = db.scalar(conn, "SELECT requisition_id FROM prod_plan WHERE id=:p", p=pid)
                db.run(conn, "DELETE FROM stock_reservation WHERE plan_id=:p", p=pid)
                db.run(conn, "DELETE FROM prod_lot WHERE plan_id=:p", p=pid)
                db.run(conn, "DELETE FROM prod_plan WHERE id=:p", p=pid)
                if req_id:
                    db.run(conn, "DELETE FROM requisition WHERE id=:r", r=req_id)
            for hid in created_headers:
                db.run(conn, "DELETE FROM stock_ledger WHERE header_id=:h", h=hid)
                db.run(conn, "DELETE FROM txn_item WHERE header_id=:h", h=hid)
                db.run(conn, "DELETE FROM txn_header WHERE id=:h", h=hid)
            for pr_id in created_products:
                db.run(conn, "DELETE FROM m_product_process WHERE product_id=:p", p=pr_id)
            for pr_id in reversed(created_products):
                db.run(conn, "DELETE FROM m_product WHERE id=:p", p=pr_id)
            for lid in created_ledgers:
                db.run(conn, "DELETE FROM m_ledger WHERE id=:l", l=lid)
            for proc in created_processes:
                db.run(conn, "DELETE FROM m_process WHERE id=:p", p=proc)
            for cid in created_cats:
                db.run(conn, "DELETE FROM m_product_category WHERE id=:c", c=cid)


if __name__ == "__main__":
    run_tests()
