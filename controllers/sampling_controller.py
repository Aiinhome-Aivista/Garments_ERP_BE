"""Sampling Order creation and listing endpoints (no Design Number or BOM required)."""
import datetime as dt
import json
from decimal import Decimal

from flask import g, jsonify, request

from app import db
from app.errors import ApiError
from controllers.auth_controller import require
from controllers.vouchers_controller import (
    D, batch_balance, lock_stock_reservations, lot_balance, next_number, post_stock, validate_stock_deduction,
)


def _finished_sample_factor(conn, product, sample_uom_id):
    if sample_uom_id == product["uom_id"]:
        return D(1)
    factor = D(db.scalar(
        conn,
        "SELECT conversion_factor FROM m_product_uom WHERE product_id=:p AND uom_id=:u",
        p=product["id"], u=sample_uom_id,
    ))
    if not factor.is_finite() or factor <= 0:
        raise ApiError(
            f"Configure a conversion from the Sample UOM to the main UOM for '{product['item_name']}' "
            "or use a finished sample item with the Sample UOM as its main UOM",
            field="uom_id",
        )
    return factor


def _next_sample_no(conn):
    max_id = db.scalar(conn, "SELECT COALESCE(MAX(id), 0) FROM sample_order") or 0
    n = max_id + 1
    while db.scalar(conn, "SELECT COUNT(*) FROM sample_order WHERE sample_no = :s", s=f"SMP/{n:04d}"):
        n += 1
    return f"SMP/{n:04d}"


@require("planning", "view")
def list_():
    q = f"%{(request.args.get('q') or '').strip()}%"
    status = (request.args.get("status") or "").strip()
    where = ["(s.sample_no LIKE :q OR s.sample_name LIKE :q OR COALESCE(l.name, '') LIKE :q)"]
    params = {"q": q}
    if status:
        where.append("s.status = :st")
        params["st"] = status
    wsql = " AND ".join(where)
    with db.tx() as conn:
        rows = db.all_(conn, f"""
            SELECT s.id, s.sample_no, s.sample_date, s.sample_name, s.design_no,
                   s.target_qty, s.received_qty, s.status, s.remarks,
                   s.approved_by, s.approved_at, ap.full_name AS approved_by_name,
                   s.finished_product_id, fp.item_name AS finished_product_name,
                   fp.name AS finished_product_display_name, fp.barcode AS finished_product_barcode,
                   s.created_at,
                   s.designer_id, l.name AS designer_name,
                   s.uom_id, u.name AS uom_name,
                   s.branch_id, b.name AS branch_name
            FROM sample_order s
            LEFT JOIN m_ledger l ON l.id = s.designer_id
            LEFT JOIN m_uom u ON u.id = s.uom_id
            LEFT JOIN m_branch b ON b.id = s.branch_id
            LEFT JOIN app_user ap ON ap.id = s.approved_by
            LEFT JOIN m_product fp ON fp.id = s.finished_product_id
            WHERE {wsql}
            ORDER BY s.id DESC
            LIMIT 200
        """, **params)
    return jsonify(rows)


@require("planning", "view")
def get_(sid):
    with db.tx() as conn:
        row = db.one(conn, """
            SELECT s.*, l.name AS designer_id__label, u.name AS uom_id__label, b.name AS branch_id__label,
                   ap.full_name AS approved_by_name,
                   fp.item_name AS finished_product_name, fp.name AS finished_product_display_name,
                   fp.barcode AS finished_product_barcode
            FROM sample_order s
            LEFT JOIN m_ledger l ON l.id = s.designer_id
            LEFT JOIN m_uom u ON u.id = s.uom_id
            LEFT JOIN m_branch b ON b.id = s.branch_id
            LEFT JOIN app_user ap ON ap.id = s.approved_by
            LEFT JOIN m_product fp ON fp.id = s.finished_product_id
            WHERE s.id = :i
        """, i=sid)
        if not row:
            raise ApiError("Sample order not found", 404)
        row["issued_materials"] = db.all_(conn, """
            SELECT smi.id, smi.sample_id, smi.txn_header_id, smi.txn_item_id,
                   smi.material_id, p.item_name AS material_name,
                   smi.godown_id, g.name AS godown_name,
                   smi.bin_no, smi.barcode, smi.batch_no,
                   smi.qty, smi.consumed_qty, smi.returned_qty,
                   (smi.qty - smi.consumed_qty - smi.returned_qty) AS balance_qty,
                   smi.uom_id, u.name AS uom_name,
                   smi.issue_date, smi.remarks,
                   h.voucher_no
            FROM sample_material_issue smi
            JOIN m_product p ON p.id = smi.material_id
            JOIN m_godown g ON g.id = smi.godown_id
            JOIN m_uom u ON u.id = smi.uom_id
            JOIN txn_header h ON h.id = smi.txn_header_id
            WHERE smi.sample_id = :i
            ORDER BY smi.id DESC
        """, i=sid)
        row["returned_materials"] = db.all_(conn, """
            SELECT smr.id, smr.sample_id, smr.issue_id, smr.txn_header_id, smr.txn_item_id,
                   smr.material_id, p.item_name AS material_name,
                   smr.godown_id, g.name AS godown_name,
                   smr.bin_no, smr.barcode, smr.batch_no,
                   smr.qty, smr.uom_id, u.name AS uom_name,
                   smr.return_date, smr.remarks,
                   h.voucher_no
            FROM sample_material_return smr
            JOIN m_product p ON p.id = smr.material_id
            JOIN m_godown g ON g.id = smr.godown_id
            JOIN m_uom u ON u.id = smr.uom_id
            JOIN txn_header h ON h.id = smr.txn_header_id
            WHERE smr.sample_id = :i
            ORDER BY smr.id DESC
        """, i=sid)
        row["receipts"] = db.all_(conn, """
            SELECT sr.id, sr.sample_id, sr.txn_header_id, sr.txn_item_id,
                   sr.product_id, p.item_name AS product_name,
                   sr.godown_id, g.name AS godown_name,
                   sr.bin_no, sr.barcode, sr.batch_no,
                   sr.qty, sr.uom_id, u.name AS uom_name,
                   sr.receipt_date, sr.remarks,
                   h.voucher_no
            FROM sample_receipt sr
            JOIN m_product p ON p.id = sr.product_id
            JOIN m_godown g ON g.id = sr.godown_id
            JOIN m_uom u ON u.id = sr.uom_id
            JOIN txn_header h ON h.id = sr.txn_header_id
            WHERE sr.sample_id = :i
            ORDER BY sr.id DESC
        """, i=sid)
    return jsonify(row)


@require("planning", "create")
def create():
    d = request.get_json(force=True) or {}
    sample_name = (d.get("sample_name") or "").strip()
    if not sample_name:
        raise ApiError("Sample Name / Description is required", field="sample_name")

    sdate = str(d.get("sample_date") or "")[:10]
    if sdate:
        try:
            dt.date.fromisoformat(sdate)
        except ValueError:
            raise ApiError("Enter a valid sample date", field="sample_date")

    try:
        target_qty = Decimal(str(d.get("target_qty") if d.get("target_qty") not in (None, "") else 1))
        if target_qty <= 0:
            raise ApiError("Target quantity must be greater than zero", field="target_qty")
    except ApiError:
        raise
    except Exception:
        raise ApiError("Target quantity must be a valid number", field="target_qty")

    designer_id = int(d["designer_id"]) if d.get("designer_id") else None
    uom_id = int(d["uom_id"]) if d.get("uom_id") else None
    branch_id = int(d["branch_id"]) if d.get("branch_id") else None
    remarks = (d.get("remarks") or "").strip() or None

    with db.tx() as conn:
        if not sdate:
            sdate = db.scalar(conn, "SELECT CURDATE()")
        if not branch_id:
            branch_id = db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        if not uom_id:
            uom_id = db.scalar(conn, "SELECT id FROM m_uom WHERE active=1 ORDER BY id LIMIT 1")

        sample_no = _next_sample_no(conn)
        sid = db.insert(conn, "sample_order", {
            "sample_no": sample_no,
            "sample_date": sdate,
            "branch_id": branch_id,
            "designer_id": designer_id,
            "sample_name": sample_name,
            "design_no": None,
            "target_qty": target_qty,
            "uom_id": uom_id,
            "status": "Open",
            "remarks": remarks,
            "created_by": g.user["id"],
        })
        created = db.one(conn, """
            SELECT s.*, l.name AS designer_name, u.name AS uom_name, b.name AS branch_name
            FROM sample_order s
            LEFT JOIN m_ledger l ON l.id = s.designer_id
            LEFT JOIN m_uom u ON u.id = s.uom_id
            LEFT JOIN m_branch b ON b.id = s.branch_id
            WHERE s.id = :i
        """, i=sid)
    return jsonify(created), 201


@require("planning", "create")
def issue_materials(sid):
    d = request.get_json(force=True) or {}
    raw_items = [r for r in (d.get("items") or []) if r.get("material_id")]
    if not raw_items:
        raise ApiError("Add at least one raw material line to issue")

    issue_date = str(d.get("issue_date") or "")[:10]
    if issue_date:
        try:
            dt.date.fromisoformat(issue_date)
        except ValueError:
            raise ApiError("Enter a valid issue date", field="issue_date")

    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] not in ("Open", "Issued"):
            raise ApiError(f"Cannot issue materials when sample order status is '{smp['status']}'")

        lock_stock_reservations(conn)
        if not issue_date:
            issue_date = db.scalar(conn, "SELECT CURDATE()")

        branch_id = smp.get("branch_id") or db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        party_id = smp.get("designer_id") or db.scalar(
            conn, "SELECT id FROM m_ledger WHERE active=1 AND ledger_type IN ('Jobworker','General','Supplier') ORDER BY id LIMIT 1"
        )
        if not party_id:
            raise ApiError("Create at least one Jobworker/Ledger party before issuing materials")

        vno, tt = next_number(conn, d.get("txn_type_id"), "Material Issue")
        txn_type_id = tt["id"]

        resolved_lines = []
        total_qty = Decimal(0)
        for idx, r in enumerate(raw_items, 1):
            mid = int(r["material_id"])
            gid = int(r["godown_id"]) if r.get("godown_id") else None
            if not gid:
                raise ApiError(f"Line {idx}: Select a godown")
            qty_val = D(r.get("qty"))
            if qty_val <= 0:
                raise ApiError(f"Line {idx}: Issue quantity must be greater than zero")

            prod = db.one(conn, "SELECT id, item_name, uom_id, enable_batch FROM m_product WHERE id = :p", p=mid)
            if not prod:
                raise ApiError(f"Line {idx}: Material not found")

            uom_id = int(r["uom_id"]) if r.get("uom_id") else prod["uom_id"]
            factor = Decimal("1.0000")
            if uom_id != prod["uom_id"]:
                conv = db.scalar(conn, "SELECT conversion_factor FROM m_product_uom WHERE product_id=:p AND uom_id=:u", p=mid, u=uom_id)
                if not conv or Decimal(str(conv)) <= 0:
                    raise ApiError(f"Line {idx}: No UOM conversion factor configured for '{prod['item_name']}'")
                factor = Decimal(str(conv))

            need_primary = qty_val * factor
            batch_no = (r.get("batch_no") or "").strip() or None
            if prod.get("enable_batch") and not batch_no:
                raise ApiError(f"Line {idx}: Batch number is required for batch-enabled item '{prod['item_name']}'")

            barcode = (r.get("barcode") or "").strip() or None
            bin_no = (r.get("bin_no") or "").strip() or ""

            on_hand_all = D(db.scalar(conn, "SELECT COALESCE(SUM(qty), 0) FROM stock_ledger WHERE product_id = :p", p=mid))
            reserved_all = D(db.scalar(conn, "SELECT COALESCE(SUM(qty), 0) FROM stock_reservation WHERE product_id = :p AND active = 1", p=mid))
            free_stock = max(on_hand_all - reserved_all, D(0))

            if barcode:
                bal = lot_balance(conn, barcode, gid, bin_no)
                if reserved_all > 0 and free_stock < need_primary and free_stock <= bal:
                    raise ApiError(f"Insufficient stock after protecting Production Plan reservations ({prod['item_name']}, Available: {free_stock}, Requested: {need_primary})")
                if bal < need_primary:
                    raise ApiError(f"Line {idx}: Insufficient stock for '{prod['item_name']}' (Available: {bal}, Requested: {need_primary})")
                if batch_no and batch_balance(conn, mid, batch_no, godown_id=gid) < need_primary:
                    raise ApiError(f"Line {idx}: Insufficient stock in Batch '{batch_no}'")
                resolved_lines.append({
                    "material_id": mid, "godown_id": gid, "bin_no": bin_no, "barcode": barcode,
                    "batch_no": batch_no, "qty": qty_val, "uom_id": uom_id, "factor": factor,
                    "primary_qty": need_primary, "remarks": (r.get("remarks") or "").strip() or None,
                })
            else:
                # Auto-pick available FIFO lot(s) in the selected godown (and batch if specified)
                q_lots = """
                    SELECT barcode, bin_no, batch_no, SUM(qty) AS bal
                    FROM stock_ledger
                    WHERE product_id = :p AND godown_id = :g
                """
                lparams = {"p": mid, "g": gid}
                if batch_no:
                    q_lots += " AND batch_no = :b"
                    lparams["b"] = batch_no
                q_lots += " GROUP BY barcode, bin_no, batch_no HAVING SUM(qty) > 0 ORDER BY MIN(txn_date), MIN(id)"
                lots = db.all_(conn, q_lots, **lparams)
                total_avail = sum(D(l["bal"]) for l in lots)
                if reserved_all > 0 and free_stock < need_primary and free_stock <= total_avail:
                    raise ApiError(f"Insufficient stock after protecting Production Plan reservations ({prod['item_name']}, Available: {free_stock}, Requested: {need_primary})")
                if total_avail < need_primary:
                    raise ApiError(f"Line {idx}: Insufficient stock for '{prod['item_name']}' in selected godown (Available: {total_avail}, Requested: {need_primary})")

                rem = need_primary
                for l in lots:
                    if rem <= 0:
                        break
                    take_primary = min(rem, D(l["bal"]))
                    take_txn = (take_primary / factor) if factor != 1 else take_primary
                    resolved_lines.append({
                        "material_id": mid, "godown_id": gid, "bin_no": l["bin_no"] or "",
                        "barcode": l["barcode"], "batch_no": l["batch_no"] or batch_no,
                        "qty": take_txn, "uom_id": uom_id, "factor": factor,
                        "primary_qty": take_primary, "remarks": (r.get("remarks") or "").strip() or None,
                    })
                    rem -= take_primary
            total_qty += qty_val

        hid = db.insert(conn, "txn_header", {
            "doc_type": "material_issue",
            "txn_type_id": txn_type_id,
            "branch_id": branch_id,
            "voucher_no": vno,
            "voucher_date": issue_date,
            "party_id": party_id,
            "remarks": f"Sampling Material Issue for {smp['sample_no']}",
            "approval_status": "Approved",
            "total_qty": total_qty,
            "created_by": g.user["id"],
        })

        for line_no, rl in enumerate(resolved_lines, 1):
            iid = db.insert(conn, "txn_item", {
                "header_id": hid,
                "line_no": line_no,
                "barcode": rl["barcode"],
                "godown_id": rl["godown_id"],
                "bin_no": rl["bin_no"],
                "batch_no": rl["batch_no"],
                "product_id": rl["material_id"],
                "qty": rl["qty"],
                "uom_id": rl["uom_id"],
                "factor": rl["factor"],
                "primary_qty": rl["primary_qty"],
                "ref_no": smp["sample_no"],
                "description": rl["remarks"],
            })
            db.insert(conn, "sample_material_issue", {
                "sample_id": sid,
                "txn_header_id": hid,
                "txn_item_id": iid,
                "material_id": rl["material_id"],
                "godown_id": rl["godown_id"],
                "bin_no": rl["bin_no"],
                "barcode": rl["barcode"],
                "batch_no": rl["batch_no"],
                "qty": rl["qty"],
                "uom_id": rl["uom_id"],
                "issue_date": issue_date,
                "remarks": rl["remarks"],
            })

        h_row = db.one(conn, "SELECT * FROM txn_header WHERE id = :i", i=hid)
        post_stock(conn, h_row, {"stock": -1})

        if smp["status"] == "Open":
            db.run(conn, "UPDATE sample_order SET status = 'Issued' WHERE id = :i", i=sid)

    return get_(sid)


@require("planning", "edit")
def record_consumption(sid):
    d = request.get_json(force=True) or {}
    items = d.get("items") or []
    if not items:
        raise ApiError("Provide at least one consumption line")

    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] not in ("Issued", "Open"):
            raise ApiError(f"Cannot record consumption when sample order status is '{smp['status']}'")

        for idx, it in enumerate(items, 1):
            issue_id = int(it.get("issue_id") or 0)
            if not issue_id:
                raise ApiError(f"Line {idx}: issue_id is required")
            consumed = D(it.get("consumed_qty"))
            if consumed < 0:
                raise ApiError(f"Line {idx}: Consumed quantity cannot be negative")

            issue = db.one(
                conn,
                "SELECT * FROM sample_material_issue WHERE id = :i AND sample_id = :s FOR UPDATE",
                i=issue_id, s=sid
            )
            if not issue:
                raise ApiError(f"Line {idx}: Issued material record not found")

            issued_q = D(issue["qty"])
            returned_q = D(issue["returned_qty"])
            if consumed + returned_q > issued_q:
                raise ApiError(
                    f"Line {idx}: Consumed ({consumed}) + Returned ({returned_q}) cannot exceed Issued ({issued_q})"
                )
            db.run(conn, "UPDATE sample_material_issue SET consumed_qty = :c WHERE id = :i", c=consumed, i=issue_id)

    return get_(sid)


@require("planning", "create")
def return_materials(sid):
    d = request.get_json(force=True) or {}
    raw_items = [r for r in (d.get("items") or []) if r.get("issue_id") and D(r.get("qty")) > 0]
    if not raw_items:
        raise ApiError("Add at least one material line with a positive return quantity")

    return_date = str(d.get("return_date") or "")[:10]
    if return_date:
        try:
            dt.date.fromisoformat(return_date)
        except ValueError:
            raise ApiError("Enter a valid return date", field="return_date")

    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] not in ("Issued", "Open"):
            raise ApiError(f"Cannot return materials when sample order status is '{smp['status']}'")

        if not return_date:
            return_date = db.scalar(conn, "SELECT CURDATE()")

        branch_id = smp.get("branch_id") or db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        party_id = smp.get("designer_id") or db.scalar(
            conn, "SELECT id FROM m_ledger WHERE active=1 AND ledger_type IN ('Jobworker','General','Supplier') ORDER BY id LIMIT 1"
        )
        if not party_id:
            raise ApiError("Create at least one Jobworker/Ledger party before returning materials")

        vno, tt = next_number(conn, d.get("txn_type_id"), "Material Recd")
        txn_type_id = tt["id"]

        resolved = []
        total_qty = Decimal(0)
        for idx, r in enumerate(raw_items, 1):
            issue_id = int(r["issue_id"])
            ret_qty = D(r.get("qty"))
            if ret_qty <= 0:
                raise ApiError(f"Line {idx}: Return quantity must be greater than zero")

            issue = db.one(
                conn,
                "SELECT * FROM sample_material_issue WHERE id = :i AND sample_id = :s FOR UPDATE",
                i=issue_id, s=sid
            )
            if not issue:
                raise ApiError(f"Line {idx}: Issued material record not found")

            issued_q = D(issue["qty"])
            consumed_q = D(issue["consumed_qty"])
            returned_q = D(issue["returned_qty"])
            if consumed_q + returned_q + ret_qty > issued_q:
                avail_ret = issued_q - consumed_q - returned_q
                raise ApiError(
                    f"Line {idx}: Return qty ({ret_qty}) exceeds remaining returnable qty ({avail_ret})"
                )

            gid = int(r["godown_id"]) if r.get("godown_id") else issue["godown_id"]
            prod_uom = db.scalar(conn, "SELECT uom_id FROM m_product WHERE id = :p", p=issue["material_id"])
            factor = Decimal("1.0000")
            if issue["uom_id"] != prod_uom:
                conv = db.scalar(
                    conn, "SELECT conversion_factor FROM m_product_uom WHERE product_id=:p AND uom_id=:u",
                    p=issue["material_id"], u=issue["uom_id"]
                )
                if conv and Decimal(str(conv)) > 0:
                    factor = Decimal(str(conv))

            resolved.append({
                "issue": issue,
                "godown_id": gid,
                "qty": ret_qty,
                "factor": factor,
                "primary_qty": ret_qty * factor,
                "remarks": (r.get("remarks") or "").strip() or None,
            })
            total_qty += ret_qty

        hid = db.insert(conn, "txn_header", {
            "doc_type": "material_return",
            "txn_type_id": txn_type_id,
            "branch_id": branch_id,
            "voucher_no": vno,
            "voucher_date": return_date,
            "party_id": party_id,
            "remarks": f"Sampling Material Return for {smp['sample_no']}",
            "approval_status": "Approved",
            "total_qty": total_qty,
            "created_by": g.user["id"],
        })

        for line_no, rl in enumerate(resolved, 1):
            iss = rl["issue"]
            iid = db.insert(conn, "txn_item", {
                "header_id": hid,
                "line_no": line_no,
                "barcode": iss["barcode"],
                "godown_id": rl["godown_id"],
                "bin_no": iss["bin_no"] or "",
                "batch_no": iss["batch_no"],
                "product_id": iss["material_id"],
                "qty": rl["qty"],
                "uom_id": iss["uom_id"],
                "factor": rl["factor"],
                "primary_qty": rl["primary_qty"],
                "ref_no": smp["sample_no"],
                "description": rl["remarks"],
            })
            db.insert(conn, "sample_material_return", {
                "sample_id": sid,
                "issue_id": iss["id"],
                "txn_header_id": hid,
                "txn_item_id": iid,
                "material_id": iss["material_id"],
                "godown_id": rl["godown_id"],
                "bin_no": iss["bin_no"] or "",
                "barcode": iss["barcode"],
                "batch_no": iss["batch_no"],
                "qty": rl["qty"],
                "uom_id": iss["uom_id"],
                "return_date": return_date,
                "remarks": rl["remarks"],
            })
            db.run(
                conn,
                "UPDATE sample_material_issue SET returned_qty = returned_qty + :q WHERE id = :i",
                q=rl["qty"], i=iss["id"]
            )

        h_row = db.one(conn, "SELECT * FROM txn_header WHERE id = :i", i=hid)
        post_stock(conn, h_row, {"stock": 1})

    return get_(sid)


@require("planning", "create")
def receive_and_complete(sid):
    d = request.get_json(force=True) or {}
    pid = int(d["product_id"]) if d.get("product_id") else None
    gid = int(d["godown_id"]) if d.get("godown_id") else None
    if not pid:
        raise ApiError("Select a finished sample product", field="product_id")
    if not gid:
        raise ApiError("Select a godown to receive into", field="godown_id")

    qty_val = D(d.get("qty"))
    if qty_val <= 0:
        raise ApiError("Receipt quantity must be greater than zero", field="qty")

    receipt_date = str(d.get("receipt_date") or "")[:10]
    if receipt_date:
        try:
            dt.date.fromisoformat(receipt_date)
        except ValueError:
            raise ApiError("Enter a valid receipt date", field="receipt_date")

    batch_no = (d.get("batch_no") or "").strip() or None
    bin_no = (d.get("bin_no") or "").strip() or ""
    remarks = (d.get("remarks") or "").strip() or None

    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] in ("Completed", "Received", "Approved", "Cancelled"):
            raise ApiError(f"Sample order is already '{smp['status']}' and cannot be received again")

        existing_rcpt = db.scalar(conn, "SELECT COUNT(*) FROM sample_receipt WHERE sample_id = :s", s=sid)
        if existing_rcpt:
            raise ApiError("A finished sample receipt already exists for this sample order")

        target_q = D(smp["target_qty"])
        received_q = D(smp.get("received_qty") or 0)
        if received_q + qty_val > target_q:
            raise ApiError(
                f"Receipt quantity ({qty_val}) exceeds sample target quantity ({target_q})"
            )

        prod = db.one(conn, "SELECT id, item_name, uom_id, enable_batch FROM m_product WHERE id = :p", p=pid)
        if not prod:
            raise ApiError("Selected product not found", field="product_id")
        if prod.get("enable_batch") and not batch_no:
            raise ApiError(f"Batch number is required for batch-enabled product '{prod['item_name']}'", field="batch_no")

        uom_id = smp["uom_id"]
        if d.get("uom_id") and str(d["uom_id"]) != str(uom_id):
            raise ApiError("Finished Sample Receipt UOM must match the Sample UOM", field="uom_id")
        factor = _finished_sample_factor(conn, prod, uom_id)

        if not receipt_date:
            receipt_date = db.scalar(conn, "SELECT CURDATE()")

        branch_id = smp.get("branch_id") or db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        party_id = smp.get("designer_id") or db.scalar(
            conn, "SELECT id FROM m_ledger WHERE active=1 AND ledger_type IN ('Jobworker','General','Supplier') ORDER BY id LIMIT 1"
        )
        if not party_id:
            raise ApiError("Create at least one Jobworker/Ledger party before receiving sample")

        vno, tt = next_number(conn, d.get("txn_type_id"), "Material Recd")
        hid = db.insert(conn, "txn_header", {
            "doc_type": "sample_receipt",
            "txn_type_id": tt["id"],
            "branch_id": branch_id,
            "voucher_no": vno,
            "voucher_date": receipt_date,
            "party_id": party_id,
            "remarks": f"Finished Sample Receipt for {smp['sample_no']}",
            "approval_status": "Approved",
            "total_qty": qty_val,
            "created_by": g.user["id"],
        })

        barcode = (d.get("barcode") or "").strip() or f"SMP{sid:04d}{hid:07d}"
        iid = db.insert(conn, "txn_item", {
            "header_id": hid,
            "line_no": 1,
            "barcode": barcode,
            "godown_id": gid,
            "bin_no": bin_no,
            "batch_no": batch_no,
            "product_id": pid,
            "qty": qty_val,
            "uom_id": uom_id,
            "factor": factor,
            "primary_qty": qty_val * factor,
            "ref_no": smp["sample_no"],
            "description": remarks,
        })

        db.insert(conn, "sample_receipt", {
            "sample_id": sid,
            "txn_header_id": hid,
            "txn_item_id": iid,
            "product_id": pid,
            "godown_id": gid,
            "bin_no": bin_no,
            "barcode": barcode,
            "batch_no": batch_no,
            "qty": qty_val,
            "uom_id": uom_id,
            "receipt_date": receipt_date,
            "remarks": remarks,
        })

        h_row = db.one(conn, "SELECT * FROM txn_header WHERE id = :i", i=hid)
        post_stock(conn, h_row, {"stock": 1})

        db.run(
            conn,
            "UPDATE sample_order SET received_qty = received_qty + :q, status = 'Completed' WHERE id = :i",
            q=qty_val, i=sid
        )

    return get_(sid)


@require("planning", "approve")
def approve_sample(sid):
    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] == "Approved":
            raise ApiError("Sample order is already approved")
        if smp["status"] != "Completed":
            raise ApiError(f"Only completed sample orders can be approved (current status: '{smp['status']}')")

        db.run(
            conn,
            "UPDATE sample_order SET status = 'Approved', approved_by = :u, approved_at = NOW() WHERE id = :i",
            u=g.user["id"], i=sid
        )

    return get_(sid)


@require("planning", "edit")
def assign_design_no(sid):
    d = request.get_json(force=True) or {}
    design_no = (d.get("design_no") or "").strip()
    if not design_no:
        raise ApiError("Design Number is required", field="design_no")
    if len(design_no) > 80:
        raise ApiError("Design Number cannot exceed 80 characters", field="design_no")

    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] != "Approved":
            raise ApiError(
                f"Design Number can only be assigned to approved sample orders (current status: '{smp['status']}')"
            )

        dup = db.one(
            conn,
            "SELECT id, sample_no FROM sample_order WHERE design_no = :dn AND id != :i",
            dn=design_no, i=sid
        )
        if dup:
            raise ApiError(
                f"Design Number '{design_no}' is already assigned to sample '{dup['sample_no']}'",
                field="design_no"
            )

        db.run(conn, "UPDATE sample_order SET design_no = :dn WHERE id = :i", dn=design_no, i=sid)

    return get_(sid)


@require("planning", "edit")
def create_finished_product(sid):
    from controllers.masters_controller import _product_before, _product_after

    d = request.get_json(silent=True) or {}
    with db.tx() as conn:
        smp = db.one(conn, "SELECT * FROM sample_order WHERE id = :i FOR UPDATE", i=sid)
        if not smp:
            raise ApiError("Sample order not found", 404)
        if smp["status"] != "Approved":
            raise ApiError(
                f"Finished Product can only be created for approved sample orders (current status: '{smp['status']}')"
            )
        if not (smp.get("design_no") or "").strip():
            raise ApiError("Assign a Design Number before creating the Finished Product")
        if smp.get("finished_product_id"):
            raise ApiError("A Finished Product has already been created for this sample order")

        lock_stock_reservations(conn)
        item_name = (d.get("item_name") or smp["design_no"]).strip()
        name = (d.get("name") or smp["sample_name"]).strip()
        uom_id = smp["uom_id"]
        if d.get("uom_id") and str(d["uom_id"]) != str(uom_id):
            raise ApiError("Finished Product UOM must match the Sample UOM", field="uom_id")
        category_id = d.get("category_id") or db.scalar(
            conn, "SELECT id FROM m_product_category WHERE active=1 ORDER BY id LIMIT 1"
        )
        if not category_id:
            raise ApiError("Create at least one Product Category before creating a Finished Product")

        raw_attrs = d.get("attr_values")
        if not raw_attrs:
            cat_attrs = db.all_(
                conn,
                "SELECT attr_no FROM m_product_category_attr WHERE category_id=:c ORDER BY attr_no",
                c=int(category_id),
            )
            raw_attrs = json.dumps({str(a["attr_no"]): smp["design_no"] for a in cat_attrs}) if cat_attrs else "{}"

        data = {
            "product_type": "Finished",
            "name": name,
            "item_name": item_name,
            "uom_id": uom_id,
            "category_id": int(category_id),
            "attr_values": raw_attrs,
            "gst_rate": d.get("gst_rate") or 0,
            "active": 1,
        }
        payload = dict(data)
        _product_before(conn, data, payload, None, sampling_design_no=smp["design_no"].strip())

        dup = db.one(conn, "SELECT id FROM m_product WHERE item_name = :n", n=data["item_name"])
        if dup:
            raise ApiError(f"Product '{data['item_name']}' already exists", field="item_name")

        new_pid = db.insert(conn, "m_product", data)
        _product_after(conn, new_pid, True)
        db.run(conn, "UPDATE sample_order SET finished_product_id = :p WHERE id = :i", p=new_pid, i=sid)

        new_barcode = db.scalar(conn, "SELECT barcode FROM m_product WHERE id=:p", p=new_pid) or f"SMP{sid:04d}{new_pid:07d}"
        rcpts = db.all_(conn, "SELECT * FROM sample_receipt WHERE sample_id = :s", s=sid)
        transfers = []
        for rcpt in rcpts:
            if rcpt["product_id"] == new_pid:
                continue
            orig_item = db.one(conn, "SELECT factor, primary_qty FROM txn_item WHERE id=:i", i=rcpt["txn_item_id"])
            factor = D(orig_item["factor"]) if orig_item and orig_item.get("factor") else D("1")
            prim_q = D(orig_item["primary_qty"]) if orig_item and orig_item.get("primary_qty") else D(rcpt["qty"]) * factor
            sample_qty = D(rcpt["qty"])
            if rcpt["uom_id"] != uom_id:
                # Historical receipts keep their original stock units on the debit.
                product = db.one(
                    conn, "SELECT id, item_name, uom_id FROM m_product WHERE id=:i", i=rcpt["product_id"]
                )
                sample_qty = prim_q / _finished_sample_factor(conn, product, uom_id)
                if sample_qty != round(sample_qty, 3):
                    raise ApiError("The existing receipt cannot be converted to Sample UOM within stock quantity precision", field="uom_id")
            transfers.append({**rcpt, "factor": factor, "primary_qty": prim_q, "sample_qty": sample_qty})

        validate_stock_deduction(conn, transfers)
        for rcpt in transfers:
            prim_q = rcpt["primary_qty"]
            factor = rcpt["factor"]
            t_date = rcpt.get("receipt_date") or db.scalar(conn, "SELECT CURDATE()")
            db.insert(conn, "stock_ledger", {
                "header_id": rcpt["txn_header_id"],
                "item_id": rcpt["txn_item_id"],
                "txn_date": t_date,
                "product_id": rcpt["product_id"],
                "barcode": rcpt["barcode"],
                "godown_id": rcpt["godown_id"],
                "bin_no": rcpt.get("bin_no") or "",
                "batch_no": rcpt.get("batch_no") or None,
                "qty": -prim_q,
                "txn_qty": -D(rcpt["qty"]),
                "uom_id": rcpt["uom_id"],
                "factor": factor,
            })
            db.insert(conn, "stock_ledger", {
                "header_id": rcpt["txn_header_id"],
                "item_id": rcpt["txn_item_id"],
                "txn_date": t_date,
                "product_id": new_pid,
                "barcode": new_barcode,
                "godown_id": rcpt["godown_id"],
                "bin_no": rcpt.get("bin_no") or "",
                "batch_no": rcpt.get("batch_no") or None,
                "qty": rcpt["sample_qty"],
                "txn_qty": rcpt["sample_qty"],
                "uom_id": uom_id,
                "factor": D(1),
            })

    return get_(sid)
