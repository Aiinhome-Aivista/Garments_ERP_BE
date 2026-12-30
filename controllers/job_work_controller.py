"""Job Work Order endpoints: plan-linked outsourcing orders, process-wise material requirements, partial issues, returns, receipts, and reports."""
import datetime as dt
from decimal import Decimal

from flask import g, jsonify, request

from app import db
from app.errors import ApiError
from controllers.auth_controller import require
from controllers.vouchers_controller import (
    D, batch_balance, lock_stock_reservations, lot_balance, next_number, post_stock, validate_stock_deduction,
)


def _next_job_no(conn):
    max_id = db.scalar(conn, "SELECT COALESCE(MAX(id), 0) FROM job_work_order") or 0
    n = max_id + 1
    while db.scalar(conn, "SELECT COUNT(*) FROM job_work_order WHERE job_no = :s", s=f"JWO/{n:04d}"):
        n += 1
    return f"JWO/{n:04d}"


def _release_plan_reservation(conn, plan_id, product_id, qty_to_release):
    """Consume/release up to qty_to_release from active stock_reservation rows for (plan_id, product_id)."""
    rem = D(qty_to_release)
    if not plan_id or rem <= 0:
        return
    rows = db.all_(
        conn,
        "SELECT id, qty FROM stock_reservation WHERE plan_id=:pl AND product_id=:p AND active=1 ORDER BY id FOR UPDATE",
        pl=plan_id, p=product_id,
    )
    for r in rows:
        if rem <= 0:
            break
        cur = D(r["qty"])
        take = min(cur, rem)
        new_q = max(cur - take, D(0))
        db.run(
            conn,
            "UPDATE stock_reservation SET qty=:q, active=:a WHERE id=:i",
            q=new_q, a=1 if new_q > 0 else 0, i=r["id"],
        )
        rem -= take


@require("planning", "view")
def list_plans():
    """Return active/accepted production plans for Job Work Order selection."""
    q = f"%{(request.args.get('q') or '').strip()}%"
    with db.tx() as conn:
        rows = db.all_(conn, """
            SELECT pp.id, pp.plan_no, pp.plan_date, pp.status, pp.remarks,
                   COUNT(fg.id) AS fg_count
            FROM prod_plan pp
            LEFT JOIN prod_plan_fg fg ON fg.plan_id = pp.id
            WHERE pp.status IN ('Accepted', 'Completed')
              AND (pp.plan_no LIKE :q OR COALESCE(pp.remarks, '') LIKE :q)
            GROUP BY pp.id, pp.plan_no, pp.plan_date, pp.status, pp.remarks
            ORDER BY pp.id DESC
            LIMIT 200
        """, q=q)
    return jsonify(rows)


@require("planning", "view")
def plan_details(plan_id):
    """Return a production plan's finished products, their configured processes, and process-wise raw materials."""
    with db.tx() as conn:
        plan = db.one(conn, "SELECT id, plan_no, plan_date, status, remarks FROM prod_plan WHERE id = :i", i=plan_id)
        if not plan:
            raise ApiError("Production plan not found", 404)

        fg_rows = db.all_(conn, """
            SELECT fg.id AS fg_id, fg.product_id, p.item_name, p.name AS product_name,
                   p.uom_id, u.name AS uom_name, p.enable_batch,
                   fg.required_qty, fg.planned_produce_qty, fg.balance_qty
            FROM prod_plan_fg fg
            JOIN m_product p ON p.id = fg.product_id
            JOIN m_uom u ON u.id = p.uom_id
            WHERE fg.plan_id = :p
            ORDER BY fg.id
        """, p=plan_id)

        for fg in fg_rows:
            procs = db.all_(conn, """
                SELECT pp.id AS product_process_id, pp.process_id, pr.name AS process_name,
                       pp.seq, pp.part_name, pp.qty AS base_qty, pp.process_rate, pp.out_status
                FROM m_product_process pp
                JOIN m_process pr ON pr.id = pp.process_id
                WHERE pp.product_id = :pid
                ORDER BY pp.seq, pp.id
            """, pid=fg["product_id"])
            for pr in procs:
                mats = db.all_(conn, """
                    SELECT ppm.id, ppm.material_id, mp.item_name AS material_name,
                           mp.enable_batch, ppm.godown_id, g.name AS godown_name,
                           ppm.item_type, ppm.qty_per_unit,
                           COALESCE(ppm.uom_id, mp.uom_id) AS uom_id,
                           u.name AS uom_name
                    FROM m_product_process_material ppm
                    JOIN m_product mp ON mp.id = ppm.material_id
                    LEFT JOIN m_godown g ON g.id = ppm.godown_id
                    LEFT JOIN m_uom u ON u.id = COALESCE(ppm.uom_id, mp.uom_id)
                    WHERE ppm.product_process_id = :ppid
                    ORDER BY ppm.seq, ppm.id
                """, ppid=pr["product_process_id"])
                pr["materials"] = mats
            fg["processes"] = procs

        plan["finished_products"] = fg_rows
    return jsonify(plan)


@require("planning", "view")
def list_():
    q = f"%{(request.args.get('q') or '').strip()}%"
    status = (request.args.get("status") or "").strip()
    jobworker_id = request.args.get("jobworker_id")
    plan_id = request.args.get("plan_id")

    where = ["(j.job_no LIKE :q OR pp.plan_no LIKE :q OR COALESCE(l.name, '') LIKE :q)"]
    params = {"q": q}
    if status:
        where.append("j.status = :st")
        params["st"] = status
    if jobworker_id:
        where.append("j.jobworker_id = :jw")
        params["jw"] = int(jobworker_id)
    if plan_id:
        where.append("j.plan_id = :pl")
        params["pl"] = int(plan_id)
    wsql = " AND ".join(where)

    with db.tx() as conn:
        rows = db.all_(conn, f"""
            SELECT j.id, j.job_no, j.job_date, j.plan_id, pp.plan_no,
                   j.jobworker_id, l.name AS jobworker_name,
                   j.branch_id, b.name AS branch_name,
                   j.status, j.remarks, j.approved_by, j.approved_at,
                   ap.full_name AS approved_by_name, j.created_at,
                   COALESCE((SELECT SUM(qty) FROM job_work_order_item WHERE job_order_id = j.id), 0) AS total_order_qty,
                   COALESCE((SELECT SUM(received_qty) FROM job_work_order_item WHERE job_order_id = j.id), 0) AS total_received_qty,
                   COALESCE((SELECT SUM(required_qty) FROM job_work_order_material WHERE job_order_id = j.id), 0) AS total_required_mat,
                   COALESCE((SELECT SUM(issued_qty) FROM job_work_order_material WHERE job_order_id = j.id), 0) AS total_issued_mat
            FROM job_work_order j
            JOIN prod_plan pp ON pp.id = j.plan_id
            LEFT JOIN m_ledger l ON l.id = j.jobworker_id
            LEFT JOIN m_branch b ON b.id = j.branch_id
            LEFT JOIN app_user ap ON ap.id = j.approved_by
            WHERE {wsql}
            ORDER BY j.id DESC
            LIMIT 200
        """, **params)
    return jsonify(rows)


@require("planning", "view")
def get_(jid):
    with db.tx() as conn:
        row = db.one(conn, """
            SELECT j.*, pp.plan_no, pp.plan_date,
                   l.name AS jobworker_id__label,
                   b.name AS branch_id__label,
                   ap.full_name AS approved_by_name
            FROM job_work_order j
            JOIN prod_plan pp ON pp.id = j.plan_id
            LEFT JOIN m_ledger l ON l.id = j.jobworker_id
            LEFT JOIN m_branch b ON b.id = j.branch_id
            LEFT JOIN app_user ap ON ap.id = j.approved_by
            WHERE j.id = :i
        """, i=jid)
        if not row:
            raise ApiError("Job Work Order not found", 404)

        row["items"] = db.all_(conn, """
            SELECT ji.id, ji.job_order_id, ji.product_id, p.item_name AS product_name,
                   p.enable_batch, ji.process_id, pr.name AS process_name,
                   ji.product_process_id, ji.qty, ji.received_qty,
                   GREATEST(ji.qty - ji.received_qty, 0) AS pending_qty,
                   ji.uom_id, u.name AS uom_name
            FROM job_work_order_item ji
            JOIN m_product p ON p.id = ji.product_id
            JOIN m_process pr ON pr.id = ji.process_id
            JOIN m_uom u ON u.id = ji.uom_id
            WHERE ji.job_order_id = :i
            ORDER BY ji.id
        """, i=jid)

        row["materials"] = db.all_(conn, """
            SELECT jm.id, jm.job_order_id, jm.job_item_id,
                   jm.product_id, fp.item_name AS finished_product_name,
                   jm.process_id, pr.name AS process_name,
                   jm.material_id, mp.item_name AS material_name, mp.enable_batch,
                   jm.godown_id, g.name AS godown_name,
                   jm.required_qty, jm.issued_qty,
                   GREATEST(jm.required_qty - jm.issued_qty, 0) AS pending_qty,
                   jm.uom_id, u.name AS uom_name
            FROM job_work_order_material jm
            JOIN m_product fp ON fp.id = jm.product_id
            JOIN m_process pr ON pr.id = jm.process_id
            JOIN m_product mp ON mp.id = jm.material_id
            LEFT JOIN m_godown g ON g.id = jm.godown_id
            JOIN m_uom u ON u.id = jm.uom_id
            WHERE jm.job_order_id = :i
            ORDER BY jm.id
        """, i=jid)

        row["issued_materials"] = db.all_(conn, """
            SELECT jwi.id, jwi.job_order_id, jwi.job_material_id, jwi.txn_header_id, jwi.txn_item_id,
                   jwi.material_id, p.item_name AS material_name,
                   jwi.godown_id, g.name AS godown_name,
                   jwi.bin_no, jwi.barcode, jwi.batch_no,
                   jwi.qty, jwi.consumed_qty, jwi.returned_qty,
                   (jwi.qty - jwi.consumed_qty - jwi.returned_qty) AS balance_qty,
                   jwi.uom_id, u.name AS uom_name,
                   jwi.issue_date, jwi.remarks, h.voucher_no
            FROM job_work_issue jwi
            JOIN m_product p ON p.id = jwi.material_id
            JOIN m_godown g ON g.id = jwi.godown_id
            JOIN m_uom u ON u.id = jwi.uom_id
            JOIN txn_header h ON h.id = jwi.txn_header_id
            WHERE jwi.job_order_id = :i
            ORDER BY jwi.id DESC
        """, i=jid)

        row["receipts"] = db.all_(conn, """
            SELECT jwr.id, jwr.job_order_id, jwr.job_item_id, jwr.txn_header_id, jwr.txn_item_id,
                   jwr.product_id, p.item_name AS product_name,
                   jwr.process_id, pr.name AS process_name,
                   jwr.godown_id, g.name AS godown_name,
                   jwr.bin_no, jwr.barcode, jwr.batch_no,
                   jwr.qty, jwr.uom_id, u.name AS uom_name,
                   jwr.receipt_date, jwr.remarks, h.voucher_no
            FROM job_work_receipt jwr
            JOIN m_product p ON p.id = jwr.product_id
            LEFT JOIN m_process pr ON pr.id = jwr.process_id
            JOIN m_godown g ON g.id = jwr.godown_id
            JOIN m_uom u ON u.id = jwr.uom_id
            JOIN txn_header h ON h.id = jwr.txn_header_id
            WHERE jwr.job_order_id = :i
            ORDER BY jwr.id DESC
        """, i=jid)
    return jsonify(row)


@require("planning", "create")
def create():
    d = request.get_json(force=True) or {}
    plan_id = int(d["plan_id"]) if d.get("plan_id") else None
    if not plan_id:
        raise ApiError("Select a Production Plan", field="plan_id")

    jobworker_id = int(d["jobworker_id"]) if d.get("jobworker_id") else None
    if not jobworker_id:
        raise ApiError("Select a Job Worker", field="jobworker_id")

    items = d.get("items") or []
    if not items:
        raise ApiError("Select at least one finished product and process", field="items")

    jdate = str(d.get("job_date") or "")[:10]
    if jdate:
        try:
            dt.date.fromisoformat(jdate)
        except ValueError:
            raise ApiError("Enter a valid job work order date", field="job_date")

    materials = d.get("materials") or []
    remarks = (d.get("remarks") or "").strip() or None

    with db.tx() as conn:
        plan = db.one(conn, "SELECT id, plan_no FROM prod_plan WHERE id = :i", i=plan_id)
        if not plan:
            raise ApiError("Production plan not found", field="plan_id")

        if not jdate:
            jdate = db.scalar(conn, "SELECT CURDATE()")
        branch_id = d.get("branch_id") or db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        jno = _next_job_no(conn)

        jid = db.insert(conn, "job_work_order", {
            "job_no": jno,
            "job_date": jdate,
            "plan_id": plan_id,
            "jobworker_id": jobworker_id,
            "branch_id": branch_id,
            "status": "Open",
            "remarks": remarks,
            "created_by": g.user["id"],
        })

        item_map = {}
        for idx, it in enumerate(items, 1):
            pid = int(it["product_id"]) if it.get("product_id") else None
            prid = int(it["process_id"]) if it.get("process_id") else None
            q = D(it.get("qty"))
            if not pid or not prid:
                raise ApiError(f"Item {idx}: Finished product and process are required", field="items")
            if q <= 0:
                raise ApiError(f"Item {idx}: Quantity must be greater than zero", field="items")
            uom_id = int(it["uom_id"]) if it.get("uom_id") else db.scalar(conn, "SELECT uom_id FROM m_product WHERE id=:p", p=pid)
            ji_id = db.insert(conn, "job_work_order_item", {
                "job_order_id": jid,
                "product_id": pid,
                "process_id": prid,
                "product_process_id": int(it["product_process_id"]) if it.get("product_process_id") else None,
                "qty": q,
                "received_qty": 0,
                "uom_id": uom_id,
            })
            item_map[(pid, prid)] = ji_id

        for idx, mat in enumerate(materials, 1):
            mid = int(mat["material_id"]) if mat.get("material_id") else None
            req_q = D(mat.get("required_qty"))
            if not mid or req_q <= 0:
                continue
            pid = int(mat["product_id"]) if mat.get("product_id") else items[0]["product_id"]
            prid = int(mat["process_id"]) if mat.get("process_id") else items[0]["process_id"]
            uom_id = int(mat["uom_id"]) if mat.get("uom_id") else db.scalar(conn, "SELECT uom_id FROM m_product WHERE id=:p", p=mid)
            db.insert(conn, "job_work_order_material", {
                "job_order_id": jid,
                "job_item_id": item_map.get((int(pid), int(prid))),
                "product_id": int(pid),
                "process_id": int(prid),
                "material_id": mid,
                "godown_id": int(mat["godown_id"]) if mat.get("godown_id") else None,
                "required_qty": req_q,
                "issued_qty": 0,
                "uom_id": uom_id,
            })

    return get_(jid)


@require("planning", "create")
def issue_materials(jid):
    d = request.get_json(force=True) or {}
    raw_items = d.get("items") or []
    if not raw_items:
        raise ApiError("Add at least one material line to issue")

    issue_date = str(d.get("issue_date") or "")[:10]
    if issue_date:
        try:
            dt.date.fromisoformat(issue_date)
        except ValueError:
            raise ApiError("Enter a valid issue date", field="issue_date")

    with db.tx() as conn:
        lock_stock_reservations(conn)

        jwo = db.one(conn, "SELECT * FROM job_work_order WHERE id = :i FOR UPDATE", i=jid)
        if not jwo:
            raise ApiError("Job Work Order not found", 404)
        if jwo["status"] in ("Approved", "Cancelled"):
            raise ApiError(f"Cannot issue materials for a '{jwo['status']}' Job Work Order")

        if not issue_date:
            issue_date = db.scalar(conn, "SELECT CURDATE()")

        branch_id = jwo.get("branch_id") or db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        party_id = jwo.get("jobworker_id") or db.scalar(
            conn, "SELECT id FROM m_ledger WHERE active=1 AND ledger_type IN ('Jobworker','General','Supplier') ORDER BY id LIMIT 1"
        )
        if not party_id:
            raise ApiError("Select a Jobworker ledger before issuing materials")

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
            jm_id = int(r["job_material_id"]) if r.get("job_material_id") else None

            if barcode:
                bal = lot_balance(conn, barcode, gid, bin_no)
                if bal < need_primary:
                    raise ApiError(f"Line {idx}: Insufficient stock for '{prod['item_name']}' (Available: {bal}, Requested: {need_primary})")
                if batch_no and batch_balance(conn, mid, batch_no, godown_id=gid) < need_primary:
                    raise ApiError(f"Line {idx}: Insufficient stock in Batch '{batch_no}'")
                resolved_lines.append({
                    "job_material_id": jm_id, "material_id": mid, "godown_id": gid, "bin_no": bin_no,
                    "barcode": barcode, "batch_no": batch_no, "qty": qty_val, "uom_id": uom_id,
                    "factor": factor, "primary_qty": need_primary, "remarks": (r.get("remarks") or "").strip() or None,
                })
            else:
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
                if total_avail < need_primary:
                    raise ApiError(f"Line {idx}: Insufficient stock for '{prod['item_name']}' in selected godown (Available: {total_avail}, Requested: {need_primary})")

                rem = need_primary
                for l in lots:
                    if rem <= 0:
                        break
                    take_primary = min(rem, D(l["bal"]))
                    take_txn = (take_primary / factor) if factor != 1 else take_primary
                    resolved_lines.append({
                        "job_material_id": jm_id, "material_id": mid, "godown_id": gid, "bin_no": l["bin_no"] or "",
                        "barcode": l["barcode"], "batch_no": l["batch_no"] or batch_no,
                        "qty": take_txn, "uom_id": uom_id, "factor": factor,
                        "primary_qty": take_primary, "remarks": (r.get("remarks") or "").strip() or None,
                    })
                    rem -= take_primary
            total_qty += qty_val

        # Group by material to validate against either the linked plan's own reservation or free stock
        mat_needs = {}
        for rl in resolved_lines:
            mat_needs[rl["material_id"]] = mat_needs.get(rl["material_id"], D(0)) + rl["primary_qty"]

        for mid, need in mat_needs.items():
            own_res = D(db.scalar(
                conn,
                "SELECT COALESCE(SUM(qty),0) FROM stock_reservation WHERE product_id=:p AND plan_id=:pl AND active=1",
                p=mid, pl=jwo["plan_id"],
            ))
            use_plan = jwo["plan_id"] if own_res >= need else None
            sub_lines = [
                {
                    "product_id": rl["material_id"], "barcode": rl["barcode"],
                    "godown_id": rl["godown_id"], "bin_no": rl["bin_no"],
                    "batch_no": rl["batch_no"], "primary_qty": rl["primary_qty"],
                }
                for rl in resolved_lines if rl["material_id"] == mid
            ]
            validate_stock_deduction(conn, sub_lines, plan_id=use_plan)

        hid = db.insert(conn, "txn_header", {
            "doc_type": "material_issue",
            "txn_type_id": txn_type_id,
            "branch_id": branch_id,
            "voucher_no": vno,
            "voucher_date": issue_date,
            "party_id": party_id,
            "remarks": f"Job Work Material Issue for {jwo['job_no']}",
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
                "ref_no": jwo["job_no"],
                "description": rl["remarks"],
            })

            jm_id = rl["job_material_id"]
            if not jm_id:
                jm_id = db.scalar(
                    conn,
                    "SELECT id FROM job_work_order_material WHERE job_order_id=:j AND material_id=:m ORDER BY (required_qty - issued_qty) DESC, id LIMIT 1",
                    j=jid, m=rl["material_id"],
                )

            db.insert(conn, "job_work_issue", {
                "job_order_id": jid,
                "job_material_id": jm_id,
                "txn_header_id": hid,
                "txn_item_id": iid,
                "material_id": rl["material_id"],
                "godown_id": rl["godown_id"],
                "bin_no": rl["bin_no"],
                "barcode": rl["barcode"],
                "batch_no": rl["batch_no"],
                "qty": rl["qty"],
                "consumed_qty": 0,
                "returned_qty": 0,
                "uom_id": rl["uom_id"],
                "issue_date": issue_date,
                "remarks": rl["remarks"],
            })

            if jm_id:
                db.run(
                    conn,
                    "UPDATE job_work_order_material SET issued_qty = issued_qty + :q WHERE id = :id",
                    q=rl["qty"], id=jm_id,
                )

        h_row = db.one(conn, "SELECT * FROM txn_header WHERE id = :i", i=hid)
        post_stock(conn, h_row, {"stock": -1})

        for mid, need in mat_needs.items():
            _release_plan_reservation(conn, jwo["plan_id"], mid, need)

        if jwo["status"] == "Open":
            db.run(conn, "UPDATE job_work_order SET status = 'Issued' WHERE id = :i", i=jid)

    return get_(jid)


@require("planning", "create")
def receive_and_complete(jid):
    d = request.get_json(force=True) or {}
    pid = int(d["product_id"]) if d.get("product_id") else None
    gid = int(d["godown_id"]) if d.get("godown_id") else None
    if not pid:
        raise ApiError("Select a finished product", field="product_id")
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
    job_item_id = int(d["job_item_id"]) if d.get("job_item_id") else None
    process_id = int(d["process_id"]) if d.get("process_id") else None

    with db.tx() as conn:
        jwo = db.one(conn, "SELECT * FROM job_work_order WHERE id = :i FOR UPDATE", i=jid)
        if not jwo:
            raise ApiError("Job Work Order not found", 404)
        if jwo["status"] in ("Approved", "Cancelled"):
            raise ApiError(f"Job Work Order is already '{jwo['status']}'")

        prod = db.one(conn, "SELECT id, item_name, uom_id, enable_batch FROM m_product WHERE id = :p", p=pid)
        if not prod:
            raise ApiError("Selected product not found", field="product_id")
        if prod.get("enable_batch") and not batch_no:
            raise ApiError(f"Batch number is required for batch-enabled product '{prod['item_name']}'", field="batch_no")

        if not job_item_id:
            jitem = db.one(
                conn,
                "SELECT * FROM job_work_order_item WHERE job_order_id=:j AND product_id=:p ORDER BY (qty - received_qty) DESC, id LIMIT 1",
                j=jid, p=pid,
            )
            if jitem:
                job_item_id = jitem["id"]
                process_id = process_id or jitem["process_id"]

        uom_id = int(d["uom_id"]) if d.get("uom_id") else prod["uom_id"]
        factor = D(1)
        if uom_id != prod["uom_id"]:
            conv = D(db.scalar(conn, "SELECT conversion_factor FROM m_product_uom WHERE product_id=:p AND uom_id=:u", p=pid, u=uom_id))
            if not conv.is_finite() or conv <= 0:
                raise ApiError(f"Configure UOM conversion for '{prod['item_name']}'", field="uom_id")
            factor = conv

        if not receipt_date:
            receipt_date = db.scalar(conn, "SELECT CURDATE()")

        branch_id = jwo.get("branch_id") or db.scalar(conn, "SELECT id FROM m_branch WHERE active=1 ORDER BY id LIMIT 1")
        party_id = jwo.get("jobworker_id") or db.scalar(
            conn, "SELECT id FROM m_ledger WHERE active=1 AND ledger_type IN ('Jobworker','General','Supplier') ORDER BY id LIMIT 1"
        )

        vno, tt = next_number(conn, d.get("txn_type_id"), "Material Recd")
        hid = db.insert(conn, "txn_header", {
            "doc_type": "job_work_receipt",
            "txn_type_id": tt["id"],
            "branch_id": branch_id,
            "voucher_no": vno,
            "voucher_date": receipt_date,
            "party_id": party_id,
            "remarks": f"Job Work Receipt for {jwo['job_no']}",
            "approval_status": "Approved",
            "total_qty": qty_val,
            "created_by": g.user["id"],
        })

        barcode = (d.get("barcode") or "").strip() or f"JWO{jid:04d}{hid:07d}"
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
            "ref_no": jwo["job_no"],
            "description": remarks,
        })

        db.insert(conn, "job_work_receipt", {
            "job_order_id": jid,
            "job_item_id": job_item_id,
            "txn_header_id": hid,
            "txn_item_id": iid,
            "product_id": pid,
            "process_id": process_id,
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

        if job_item_id:
            db.run(
                conn,
                "UPDATE job_work_order_item SET received_qty = received_qty + :q WHERE id = :id",
                q=qty_val, id=job_item_id,
            )

        remaining = D(db.scalar(
            conn,
            "SELECT COALESCE(SUM(GREATEST(qty - received_qty, 0)), 0) FROM job_work_order_item WHERE job_order_id = :j",
            j=jid,
        ))
        if remaining <= 0 or d.get("mark_completed"):
            db.run(conn, "UPDATE job_work_order SET status = 'Completed' WHERE id = :i", i=jid)

    return get_(jid)


@require("planning", "approve")
def approve(jid):
    with db.tx() as conn:
        jwo = db.one(conn, "SELECT * FROM job_work_order WHERE id = :i FOR UPDATE", i=jid)
        if not jwo:
            raise ApiError("Job Work Order not found", 404)
        if jwo["status"] == "Approved":
            raise ApiError("Job Work Order is already approved")
        if jwo["status"] != "Completed":
            raise ApiError(f"Only completed Job Work Orders can be approved (current status: '{jwo['status']}')")

        db.run(
            conn,
            "UPDATE job_work_order SET status = 'Approved', approved_by = :u, approved_at = NOW() WHERE id = :i",
            u=g.user["id"], i=jid,
        )
    return get_(jid)


@require("planning", "view")
def report():
    """Pending vs Issued material report across Job Work Orders."""
    jobworker_id = request.args.get("jobworker_id")
    plan_id = request.args.get("plan_id")
    status = (request.args.get("status") or "").strip()

    where = ["1=1"]
    params = {}
    if jobworker_id:
        where.append("j.jobworker_id = :jw")
        params["jw"] = int(jobworker_id)
    if plan_id:
        where.append("j.plan_id = :pl")
        params["pl"] = int(plan_id)
    if status:
        where.append("j.status = :st")
        params["st"] = status
    wsql = " AND ".join(where)

    with db.tx() as conn:
        rows = db.all_(conn, f"""
            SELECT j.id AS job_order_id, j.job_no, j.job_date, j.status,
                   pp.plan_no, l.name AS jobworker_name,
                   fp.item_name AS finished_product_name,
                   pr.name AS process_name,
                   mp.item_name AS material_name,
                   jm.required_qty, jm.issued_qty,
                   GREATEST(jm.required_qty - jm.issued_qty, 0) AS pending_qty,
                   u.name AS uom_name
            FROM job_work_order_material jm
            JOIN job_work_order j ON j.id = jm.job_order_id
            JOIN prod_plan pp ON pp.id = j.plan_id
            LEFT JOIN m_ledger l ON l.id = j.jobworker_id
            JOIN m_product fp ON fp.id = jm.product_id
            JOIN m_process pr ON pr.id = jm.process_id
            JOIN m_product mp ON mp.id = jm.material_id
            JOIN m_uom u ON u.id = jm.uom_id
            WHERE {wsql}
            ORDER BY j.id DESC, jm.id
            LIMIT 500
        """, **params)
    return jsonify(rows)

