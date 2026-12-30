from flask import Blueprint, jsonify

from app import db
from controllers.auth_controller import login_required



@login_required
def dashboard():
    with db.tx() as c:
        pend = {r["doc_type"]: r["n"] for r in db.all_(c, "SELECT doc_type, COUNT(*) n FROM txn_header WHERE approval_status='Pending' GROUP BY doc_type")}
        flow = {
            "orders_open": db.scalar(c, "SELECT COUNT(DISTINCT src_header_id) FROM (SELECT h.id src_header_id, i.qty - COALESCE((SELECT SUM(x.qty) FROM txn_item x "
                                        "JOIN txn_header xh ON xh.id=x.header_id WHERE x.src_item_id=i.id AND xh.approval_status<>'Rejected'),0) pend "
                                        "FROM txn_item i JOIN txn_header h ON h.id=i.header_id WHERE h.doc_type='sales_order' AND h.approval_status='Approved') t WHERE pend>0"),
            "plans": db.scalar(c, "SELECT COUNT(*) FROM prod_plan WHERE status='Accepted'"),
            "req_open": db.scalar(c, "SELECT COUNT(*) FROM requisition WHERE status='Open'"),
            "po_open": db.scalar(c, "SELECT COUNT(DISTINCT src_header_id) FROM (SELECT h.id src_header_id, i.qty - COALESCE((SELECT SUM(x.qty) FROM txn_item x "
                                    "JOIN txn_header xh ON xh.id=x.header_id WHERE x.src_item_id=i.id AND xh.approval_status<>'Rejected'),0) pend "
                                    "FROM txn_item i JOIN txn_header h ON h.id=i.header_id WHERE h.doc_type='purchase_order' AND h.approval_status='Approved') t WHERE pend>0"),
            "grn_uninvoiced": db.scalar(c, "SELECT COUNT(DISTINCT src_header_id) FROM (SELECT h.id src_header_id, i.qty - COALESCE((SELECT SUM(x.qty) FROM txn_item x "
                                           "JOIN txn_header xh ON xh.id=x.header_id WHERE x.src_item_id=i.id AND xh.approval_status<>'Rejected'),0) pend "
                                           "FROM txn_item i JOIN txn_header h ON h.id=i.header_id WHERE h.doc_type='grn' AND h.approval_status='Approved') t WHERE pend>0"),
            "challan_uninvoiced": db.scalar(c, "SELECT COUNT(DISTINCT src_header_id) FROM (SELECT h.id src_header_id, i.qty - COALESCE((SELECT SUM(x.qty) FROM txn_item x "
                                               "JOIN txn_header xh ON xh.id=x.header_id WHERE x.src_item_id=i.id AND xh.approval_status<>'Rejected'),0) pend "
                                               "FROM txn_item i JOIN txn_header h ON h.id=i.header_id WHERE h.doc_type='challan' AND h.approval_status='Approved') t WHERE pend>0"),
        }
        sales = db.all_(c, "SELECT DATE_FORMAT(voucher_date,'%Y-%m') ym, SUM(total_value) v FROM txn_header WHERE doc_type='sales' AND approval_status='Approved' "
                           "AND voucher_date >= DATE_SUB(CURDATE(), INTERVAL 5 MONTH) GROUP BY ym ORDER BY ym")
        purchases = db.all_(c, "SELECT DATE_FORMAT(voucher_date,'%Y-%m') ym, SUM(total_value) v FROM txn_header WHERE doc_type='purchase' AND approval_status='Approved' "
                               "AND voucher_date >= DATE_SUB(CURDATE(), INTERVAL 5 MONTH) GROUP BY ym ORDER BY ym")
        low = db.scalar(c, "SELECT COUNT(*) FROM m_product p WHERE p.active=1 AND p.min_stock>0 AND "
                           "COALESCE((SELECT SUM(qty) FROM stock_ledger WHERE product_id=p.id),0) < p.min_stock")
        recent = db.all_(c, "SELECT h.id,h.doc_type,h.voucher_no,h.voucher_date,h.total_value,h.approval_status,pa.name party_name FROM txn_header h "
                            "JOIN m_ledger pa ON pa.id=h.party_id ORDER BY h.id DESC LIMIT 25")
        stock_pcs = float(db.scalar(c, "SELECT COALESCE(SUM(qty),0) FROM stock_ledger") or 0)
        reserved_pcs = float(db.scalar(c, "SELECT COALESCE(SUM(qty),0) FROM stock_reservation WHERE active=1") or 0)
        counts = {"products": db.scalar(c, "SELECT COUNT(*) FROM m_product WHERE active=1"),
                  "parties": db.scalar(c, "SELECT COUNT(*) FROM m_ledger WHERE active=1 AND ledger_type IN ('Customer','Supplier')"),
                  "stock_pcs": stock_pcs,
                  "reserved_pcs": reserved_pcs,
                  "free_pcs": max(0.0, stock_pcs - reserved_pcs)}

        lot_rows = db.all_(
            c,
            "SELECT l.id, l.lot_no, l.planned_qty, l.rejected_qty, l.wastage_qty, l.status, "
            "p.plan_no, pr.item_name AS product_name, "
            "COALESCE((SELECT SUM(ti.qty * COALESCE(ti.factor, 1.0)) "
            "          FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
            "          WHERE th.doc_type='material_recd' AND th.lot_id=l.id AND th.approval_status='Approved'), 0) AS produced_qty "
            "FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id JOIN m_product pr ON pr.id=l.product_id "
            "ORDER BY l.id DESC",
        )
        lot_overview = {"open": 0, "completed": 0, "cancelled": 0, "total": len(lot_rows), "planned": 0.0, "produced": 0.0}
        active_lots = []
        for lr in lot_rows:
            pl = float(lr["planned_qty"] or 0)
            pr = float(lr["produced_qty"] or 0)
            rj = float(lr["rejected_qty"] or 0)
            ws = float(lr["wastage_qty"] or 0)
            lot_overview["planned"] += pl
            lot_overview["produced"] += pr
            if lr["status"] == "Open":
                lot_overview["open"] += 1
                if len(active_lots) < 5:
                    pct = min(100.0, round(((pr + rj + ws) / pl * 100.0) if pl > 0 else 0.0, 1))
                    active_lots.append({
                        "id": lr["id"],
                        "lot_no": lr["lot_no"],
                        "plan_no": lr["plan_no"],
                        "product_name": lr["product_name"],
                        "planned_qty": pl,
                        "produced_qty": pr,
                        "progress_pct": pct,
                    })
            elif lr["status"] == "Completed":
                lot_overview["completed"] += 1
            elif lr["status"] == "Cancelled":
                lot_overview["cancelled"] += 1

        smp_counts = {r["status"]: r["n"] for r in db.all_(c, "SELECT status, COUNT(*) n FROM sample_order GROUP BY status")}
        sampling_overview = {
            "open": smp_counts.get("Open", 0),
            "completed": smp_counts.get("Completed", 0),
            "approved": smp_counts.get("Approved", 0),
            "total": sum(smp_counts.values()),
        }
    return jsonify({
        "pending_approvals": pend,
        "flow": flow,
        "sales_trend": sales,
        "purchase_trend": purchases,
        "low_stock": low,
        "recent": recent,
        "counts": counts,
        "lot_overview": lot_overview,
        "active_lots": active_lots,
        "sampling_overview": sampling_overview,
    })
