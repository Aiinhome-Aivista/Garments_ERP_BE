"""Production planning (sales orders -> FG balance -> BOM material need -> requisition) and Requisition for PO."""
from decimal import Decimal

from flask import g, jsonify, request

from app import db
from controllers.auth_controller import require
from app.errors import ApiError
from controllers.stock_controller import free_stock, stock_summary
from controllers.vouchers_controller import D, PENDING_SQL, lock_stock_reservations, next_number


MAX_DEPTH = 5

def _f(x):
    return float(D(x))

def _pick_type(conn, kind, given=None):
    if given:
        return int(given)
    tid = db.scalar(conn, "SELECT id FROM m_txn_type WHERE txn_kind=:k AND active=1 ORDER BY id LIMIT 1", k=kind)
    if not tid:
        raise ApiError(f"Create a transaction type of kind '{kind}' first (Masters > Transaction types)")
    return tid


# ------------------------------------------------------------------ analysis
def _po_pending(conn, pid):
    rows = db.all_(conn, PENDING_SQL.format(party=""), kind="purchase_order", excl=0)
    return sum(D(r["pending_qty"]) for r in rows if r["product_id"] == pid)

def _planned_maps(conn):
    item_planned = {
        r["order_item_id"]: D(r["qty"])
        for r in db.all_(
            conn,
            "SELECT po.order_item_id, COALESCE(SUM(po.planned_qty), 0) AS qty "
            "FROM prod_plan_order po JOIN prod_plan p ON p.id=po.plan_id "
            "WHERE po.order_item_id IS NOT NULL AND p.status IN ('Accepted', 'Completed') "
            "GROUP BY po.order_item_id",
        )
    }
    legacy_orders = {
        r["order_id"]
        for r in db.all_(
            conn,
            "SELECT po.order_id FROM prod_plan_order po JOIN prod_plan p ON p.id=po.plan_id "
            "WHERE po.order_item_id IS NULL AND p.status IN ('Accepted', 'Completed')",
        )
    }
    return item_planned, legacy_orders


def analyze(conn, order_ids, item_ids=None, item_qtys=None, fg_overrides=None, material_overrides=None):
    if not order_ids and not item_ids:
        raise ApiError("Select at least one sales order or item")
    item_planned, legacy_orders = _planned_maps(conn)
    all_lines = db.all_(conn, PENDING_SQL.format(party=""), kind="sales_order", excl=0)
    oid_set = set(order_ids or [])
    iid_set = set(item_ids or [])
    qty_map = item_qtys or {}
    fg_ov = fg_overrides or {}
    mat_ov = material_overrides or {}
    lines = []
    selected_items = []
    for r in all_lines:
        iid = r["src_item_id"]
        if iid_set and iid not in iid_set:
            continue
        if not iid_set and oid_set and r["src_header_id"] not in oid_set:
            continue
        if r["src_header_id"] in legacy_orders:
            continue
        bal = D(r["pending_qty"]) - D(item_planned.get(iid, 0))
        if bal <= 0:
            continue
        if iid in qty_map:
            plan_q = D(qty_map[iid])
            if plan_q <= 0:
                raise ApiError("Plan Qty must be greater than 0", field="items")
            if plan_q > bal:
                raise ApiError(f"Plan Qty ({plan_q}) exceeds remaining Balance Qty ({bal})", field="items")
        else:
            plan_q = bal
        r_copy = dict(r)
        r_copy["plan_qty"] = plan_q
        lines.append(r_copy)
        selected_items.append({
            "order_id": r["src_header_id"],
            "order_item_id": iid,
            "product_id": r["product_id"],
            "pending_qty_at_plan_time": bal,
            "planned_qty": plan_q,
        })
    if not lines:
        raise ApiError("The selected orders/items have no remaining balance to plan")
    need = {}
    for r in lines:
        need[r["product_id"]] = need.get(r["product_id"], 0) + r["plan_qty"]
    names = lambda pid: db.scalar(conn, "SELECT item_name FROM m_product WHERE id=:i", i=pid)
    uom = lambda pid: db.scalar(conn, "SELECT u.name FROM m_product p JOIN m_uom u ON u.id=p.uom_id WHERE p.id=:i", i=pid)

    fg, produce_qtys, fg_reserved = [], {}, {}
    for pid, req in need.items():
        tot_fg, blk_fg, free_fg = stock_summary(conn, pid)
        free = max(D(free_fg), D(0))
        bal = max(req - free, D(0))
        if pid in fg_ov and fg_ov[pid] is not None and str(fg_ov[pid]).strip() != "":
            prod_q = D(fg_ov[pid])
            if prod_q < 0:
                raise ApiError(f"Planned production qty for {names(pid)} cannot be negative", field="fg_overrides")
        else:
            prod_q = bal
        order_tagged = min(prod_q, bal)
        excess_free = max(prod_q - bal, D(0))
        produce_qtys[pid] = prod_q
        fg_reserved[pid] = min(req, free)
        fg.append({
            "product_id": pid,
            "item_name": names(pid),
            "uom": uom(pid),
            "required_qty": _f(req),
            "total_stock": _f(tot_fg),
            "blocked_qty": _f(blk_fg),
            "free_stock": _f(free),
            "balance_qty": _f(bal),
            "planned_produce_qty": _f(prod_q),
            "order_tagged_qty": _f(order_tagged),
            "excess_free_qty": _f(excess_free),
            "reserve_qty": _f(fg_reserved[pid]),
        })

    raw, detail, used_free = {}, [], {}

    def explode(pid, qty, depth, root):
        # Fetch processes and materials from relational table m_product_process_material
        rows = db.all_(conn, """
            SELECT pp.id AS pp_id, pp.seq, pp.process_id, pp.out_status, pr.name AS process_name,
                   ppm.material_id, ppm.item_type, ppm.qty_per_unit, ppm.uom_id
            FROM m_product_process pp
            JOIN m_process pr ON pr.id = pp.process_id
            JOIN m_product_process_material ppm ON ppm.product_process_id = pp.id
            WHERE pp.product_id = :p
            ORDER BY pp.seq, ppm.seq, ppm.id
        """, p=pid)

        # Legacy fallback if no rows in m_product_process_material:
        if not rows:
            rows = db.all_(conn, """
                SELECT pp.id AS pp_id, pp.seq, pp.process_id, pp.out_status, pr.name AS process_name,
                       pp.material_id, 'Raw Material' AS item_type, pp.qty AS qty_per_unit, p.uom_id
                FROM m_product_process pp
                JOIN m_process pr ON pr.id = pp.process_id
                JOIN m_product p ON p.id = pp.material_id
                WHERE pp.product_id = :p AND pp.material_id IS NOT NULL AND pp.qty > 0
                ORDER BY pp.seq
            """, p=pid)

        for r in rows:
            if not r.get("material_id"):
                continue
            need_q = qty * D(r["qty_per_unit"])
            if need_q <= 0:
                continue
            mid = r["material_id"]
            detail.append({"fg": names(root), "process": r["process_name"], "part_name": r.get("item_type") or "", "material": names(mid),
                           "per_unit": _f(r["qty_per_unit"]), "required": _f(need_q), "out_status": r.get("out_status") or "WIP"})
            has_bom = db.scalar(conn, """
                SELECT COUNT(*) FROM m_product_process pp
                LEFT JOIN m_product_process_material ppm ON ppm.product_process_id = pp.id
                WHERE pp.product_id = :p AND (ppm.material_id IS NOT NULL OR pp.material_id IS NOT NULL)
            """, p=mid)
            if has_bom and depth < MAX_DEPTH:              # semi-finished input: use its free stock, explode the rest
                left = max(D(free_stock(conn, mid)) - used_free.get(mid, D(0)), D(0))
                take = min(need_q, left)
                used_free[mid] = used_free.get(mid, D(0)) + take
                if need_q - take > 0:
                    explode(mid, need_q - take, depth + 1, root)
            else:
                raw[mid] = raw.get(mid, D(0)) + need_q

    missing = []
    for product in fg:
        pid = product["product_id"]
        if produce_qtys[pid] > 0:
            detail_count = len(detail)
            explode(pid, produce_qtys[pid], 0, pid)
            if len(detail) == detail_count:
                missing.append(product["item_name"] or f"Product #{pid}")

    materials = []
    for mid, req in raw.items():
        tot_m, blk_m, _ = stock_summary(conn, mid)
        free = max(D(tot_m) - D(blk_m) - fg_reserved.get(mid, D(0)), D(0))
        po = _po_pending(conn, mid)
        suggested = max(req - free, D(0))
        if mid in mat_ov and mat_ov[mid] is not None and str(mat_ov[mid]).strip() != "":
            pr_q = D(mat_ov[mid])
            if pr_q < 0:
                raise ApiError(f"Requisition qty for {names(mid)} cannot be negative", field="material_overrides")
            override_val = _f(pr_q)
        else:
            pr_q = suggested
            override_val = None
        materials.append({
            "product_id": mid,
            "item_name": names(mid),
            "uom": uom(mid),
            "required_qty": _f(req),
            "total_stock": _f(tot_m),
            "blocked_qty": _f(blk_m),
            "free_stock": _f(free),
            "po_pending": _f(po),
            "suggested_requisition_qty": _f(suggested),
            "shortfall_qty": _f(pr_q),
            "override_pr_qty": override_val,
            "reserve_qty": _f(min(req, free)),
        })
    materials.sort(key=lambda m: m["item_name"])
    return {"fg": fg, "materials": materials, "detail": detail, "no_bom": missing,
            "orders": sorted({(r["src_header_id"], r["src_no"]) for r in lines}),
            "selected_items": selected_items}


@require("planning", "view")
def open_orders():
    a = request.args
    customer_q = (a.get("customer") or "").strip().lower()
    order_type_q = (a.get("order_type") or "").strip()
    date_from = (a.get("date_from") or "").strip()[:10]
    date_to = (a.get("date_to") or "").strip()[:10]
    order_no_q = (a.get("order_no") or "").strip().lower()
    page = max(1, int(a.get("page") or 1))
    page_size = max(1, min(100, int(a.get("page_size") or 20)))

    with db.tx() as conn:
        rows = db.all_(conn, PENDING_SQL.format(party=""), kind="sales_order", excl=0)
        item_planned, legacy_orders = _planned_maps(conn)
        hdr_ids = list({r["src_header_id"] for r in rows})
        hdr_meta = {}
        if hdr_ids:
            for hm in db.all_(
                conn,
                "SELECT h.id, h.order_type, l.name AS party_name "
                "FROM txn_header h JOIN m_ledger l ON l.id=h.party_id "
                "WHERE h.id IN (" + ",".join(str(int(x)) for x in hdr_ids) + ")",
            ):
                hdr_meta[hm["id"]] = hm

        by = {}
        for r in rows:
            oid = r["src_header_id"]
            meta = hdr_meta.get(oid, {})
            ordered_q = float(r["pending_qty"])
            if oid in legacy_orders:
                planned_q = ordered_q
            else:
                planned_q = float(item_planned.get(r["src_item_id"], 0))
            bal_q = max(0.0, ordered_q - planned_q)

            o = by.setdefault(oid, {
                "id": oid,
                "voucher_no": r["src_no"],
                "voucher_date": str(r["src_date"])[:10] if r.get("src_date") else "",
                "party": meta.get("party_name") or "",
                "order_type": meta.get("order_type") or "Customer Order",
                "lines": 0,
                "ordered_qty": 0.0,
                "already_planned_qty": 0.0,
                "balance_qty": 0.0,
                "pending_qty": 0.0,
                "items": [],
            })
            o["lines"] += 1
            o["ordered_qty"] += ordered_q
            o["already_planned_qty"] += planned_q
            o["balance_qty"] += bal_q
            o["pending_qty"] += bal_q
            o["items"].append({
                "order_id": oid,
                "order_item_id": r["src_item_id"],
                "product_id": r["product_id"],
                "item_name": r["item_name"],
                "uom": r.get("uom") or "",
                "ordered_qty": ordered_q,
                "already_planned_qty": planned_q,
                "balance_qty": bal_q,
            })

        filtered = []
        for o in by.values():
            if o["balance_qty"] <= 0:
                continue
            if customer_q and customer_q not in (o["party"] or "").lower():
                continue
            if order_type_q and o["order_type"] != order_type_q:
                continue
            if order_no_q and order_no_q not in (o["voucher_no"] or "").lower():
                continue
            if date_from and o["voucher_date"] < date_from:
                continue
            if date_to and o["voucher_date"] > date_to:
                continue
            filtered.append(o)

        filtered.sort(key=lambda x: x["id"], reverse=True)
        total = len(filtered)
        start = (page - 1) * page_size
        paged = filtered[start:start + page_size]

    return jsonify({"rows": paged, "total": total, "page": page, "page_size": page_size})


def _parse_plan_selection(d):
    order_ids = [int(x) for x in d.get("order_ids", [])]
    item_ids = [int(x) for x in d.get("item_ids", [])]
    item_qtys = {}
    for it in (d.get("items") or []):
        if it.get("order_item_id") is not None and it.get("planned_qty") is not None:
            iid = int(it["order_item_id"])
            item_qtys[iid] = it["planned_qty"]
            if iid not in item_ids:
                item_ids.append(iid)
    fg_overrides = {}
    for k, v in (d.get("fg_overrides") or {}).items():
        if v is not None and str(v).strip() != "":
            fg_overrides[int(k)] = v
    material_overrides = {}
    for k, v in (d.get("material_overrides") or {}).items():
        if v is not None and str(v).strip() != "":
            material_overrides[int(k)] = v
    return order_ids, item_ids or None, item_qtys or None, fg_overrides or None, material_overrides or None


@require("planning", "view")
def analyze_():
    d = request.get_json(force=True) or {}
    order_ids, item_ids, item_qtys, fg_overrides, material_overrides = _parse_plan_selection(d)
    with db.tx() as conn:
        res = analyze(conn, order_ids, item_ids, item_qtys, fg_overrides, material_overrides)
    res["orders"] = [{"id": a, "voucher_no": b} for a, b in res["orders"]]
    return jsonify(res)


def _execute_plan_rows(conn, pid, plan_no, res, req_txn_type_id=None):
    """Create FG/RM reservations, production LOTS, and one consolidated Purchase Requisition."""
    lots = []
    lot_seq = 0
    for f in res["fg"]:
        fg_id = f.get("fg_row_id")
        if not fg_id:
            fg_id = db.insert(conn, "prod_plan_fg", {
                "plan_id": pid,
                "product_id": f["product_id"],
                "required_qty": f["required_qty"],
                "free_stock": f["free_stock"],
                "balance_qty": f["balance_qty"],
                "planned_produce_qty": f["planned_produce_qty"],
                "excess_free_qty": f["excess_free_qty"],
            })
        if f["reserve_qty"] > 0:
            db.insert(conn, "stock_reservation", {"plan_id": pid, "product_id": f["product_id"], "qty": f["reserve_qty"]})
        if D(f["planned_produce_qty"]) > 0:
            lot_seq += 1
            lot_no = f"{plan_no}-L{lot_seq:02d}"
            db.insert(conn, "prod_lot", {
                "lot_no": lot_no,
                "plan_id": pid,
                "plan_fg_id": fg_id,
                "product_id": f["product_id"],
                "planned_qty": f["planned_produce_qty"],
                "order_tagged_qty": f["order_tagged_qty"],
                "free_stock_qty": f["excess_free_qty"],
                "status": "Open",
            })
            lots.append({
                "lot_no": lot_no,
                "product_id": f["product_id"],
                "planned_qty": f["planned_produce_qty"],
                "order_tagged_qty": f["order_tagged_qty"],
                "free_stock_qty": f["excess_free_qty"],
            })

    short = []
    for m in res["materials"]:
        if not m.get("mat_row_id"):
            db.insert(conn, "prod_plan_material", {
                "plan_id": pid,
                "product_id": m["product_id"],
                "required_qty": m["required_qty"],
                "total_stock": m["total_stock"],
                "blocked_qty": m["blocked_qty"],
                "free_stock": m["free_stock"],
                "po_pending": m["po_pending"],
                "shortfall_qty": m["shortfall_qty"],
                "override_pr_qty": m["override_pr_qty"],
            })
        if m["reserve_qty"] > 0:
            db.insert(conn, "stock_reservation", {"plan_id": pid, "product_id": m["product_id"], "qty": m["reserve_qty"]})
        if D(m["shortfall_qty"]) > 0:
            short.append(m)

    req_no = None
    if short:
        req_tt = _pick_type(conn, "Requisition", req_txn_type_id)
        req_no, _ = next_number(conn, req_tt, "Requisition")
        rid = db.insert(conn, "requisition", {
            "req_no": req_no,
            "req_date": db.scalar(conn, "SELECT CURDATE()"),
            "source": "Planning",
            "plan_id": pid,
            "txn_type_id": req_tt,
            "created_by": g.user["id"],
            "remarks": f"Auto from plan {plan_no}",
        })
        for m in short:
            db.insert(conn, "requisition_item", {"requisition_id": rid, "product_id": m["product_id"], "qty": m["shortfall_qty"]})
        db.run(conn, "UPDATE prod_plan SET requisition_id=:r WHERE id=:p", r=rid, p=pid)
    return req_no, lots


@require("planning", "create")
def accept():
    d = request.get_json(force=True) or {}
    order_ids, item_ids, item_qtys, fg_overrides, material_overrides = _parse_plan_selection(d)
    target_status = (d.get("status") or "Accepted").strip()
    if target_status not in ("Draft", "Accepted"):
        raise ApiError("Invalid plan status; must be Draft or Accepted", field="status")
    idem_key = (d.get("idempotency_key") or "").strip()[:64] or None

    with db.tx() as conn:
        # Stock is shared across plan number series. Lock all series before the
        # first consistent read so the analysis sees the previous plan's commit.
        if not lock_stock_reservations(conn):
            raise ApiError("Create a transaction type of kind 'Production Plan' first (Masters > Transaction types)")

        if idem_key:
            existing = db.one(
                conn,
                "SELECT p.id, p.plan_no, p.status, r.req_no FROM prod_plan p "
                "LEFT JOIN requisition r ON r.id=p.requisition_id "
                "WHERE p.idempotency_key=:k",
                k=idem_key,
            )
            if existing:
                lots = db.all_(
                    conn,
                    "SELECT lot_no, product_id, planned_qty, order_tagged_qty, free_stock_qty "
                    "FROM prod_lot WHERE plan_id=:p ORDER BY id",
                    p=existing["id"],
                )
                return jsonify({
                    "id": existing["id"],
                    "plan_no": existing["plan_no"],
                    "status": existing["status"],
                    "requisition_no": existing["req_no"],
                    "lots": lots,
                    "idempotent_replay": True,
                }), 200

        res = analyze(conn, order_ids, item_ids, item_qtys, fg_overrides, material_overrides)
        if res["no_bom"]:
            raise ApiError(
                "A valid process-wise BOM is required for production of: " + ", ".join(res["no_bom"]),
                field="no_bom",
            )
        plan_no, _ = next_number(conn, _pick_type(conn, "Production Plan", d.get("txn_type_id")), "Production Plan")
        pid = db.insert(conn, "prod_plan", {
            "plan_no": plan_no,
            "plan_date": (d.get("plan_date") or "")[:10] or db.scalar(conn, "SELECT CURDATE()"),
            "status": target_status,
            "remarks": (d.get("remarks") or "").strip() or None,
            "txn_type_id": d.get("txn_type_id"),
            "idempotency_key": idem_key,
            "created_by": g.user["id"],
        })
        for it in res["selected_items"]:
            db.insert(conn, "prod_plan_order", {
                "plan_id": pid,
                "order_id": it["order_id"],
                "order_item_id": it["order_item_id"],
                "product_id": it["product_id"],
                "pending_qty_at_plan_time": it["pending_qty_at_plan_time"],
                "planned_qty": it["planned_qty"],
            })

        if target_status == "Draft":
            for f in res["fg"]:
                db.insert(conn, "prod_plan_fg", {
                    "plan_id": pid,
                    "product_id": f["product_id"],
                    "required_qty": f["required_qty"],
                    "free_stock": f["free_stock"],
                    "balance_qty": f["balance_qty"],
                    "planned_produce_qty": f["planned_produce_qty"],
                    "excess_free_qty": f["excess_free_qty"],
                })
            for m in res["materials"]:
                db.insert(conn, "prod_plan_material", {
                    "plan_id": pid,
                    "product_id": m["product_id"],
                    "required_qty": m["required_qty"],
                    "total_stock": m["total_stock"],
                    "blocked_qty": m["blocked_qty"],
                    "free_stock": m["free_stock"],
                    "po_pending": m["po_pending"],
                    "shortfall_qty": m["shortfall_qty"],
                    "override_pr_qty": m["override_pr_qty"],
                })
            return jsonify({"id": pid, "plan_no": plan_no, "status": "Draft", "requisition_no": None, "lots": []}), 201

        req_no, lots = _execute_plan_rows(conn, pid, plan_no, res, d.get("req_txn_type_id"))
    return jsonify({"id": pid, "plan_no": plan_no, "status": "Accepted", "requisition_no": req_no, "lots": lots}), 201


@require("planning", "create")
def plan_execute(pid):
    d = request.get_json(silent=True) or {}
    with db.tx() as conn:
        if not lock_stock_reservations(conn):
            raise ApiError("Create a transaction type of kind 'Production Plan' first (Masters > Transaction types)")
        p = db.one(conn, "SELECT * FROM prod_plan WHERE id=:i FOR UPDATE", i=pid)
        if not p:
            raise ApiError("Production Plan not found", 404)
        if p["status"] == "Accepted":
            req_no = db.scalar(conn, "SELECT req_no FROM requisition WHERE id=:r", r=p["requisition_id"]) if p.get("requisition_id") else None
            lots = db.all_(conn, "SELECT lot_no, product_id, planned_qty, order_tagged_qty, free_stock_qty FROM prod_lot WHERE plan_id=:p ORDER BY id", p=pid)
            return jsonify({"id": pid, "plan_no": p["plan_no"], "status": "Accepted", "requisition_no": req_no, "lots": lots, "idempotent_replay": True})
        if p["status"] != "Draft":
            raise ApiError(f"Only Draft plans can be executed (current status: {p['status']})")

        po_rows = db.all_(conn, "SELECT order_id, order_item_id, planned_qty FROM prod_plan_order WHERE plan_id=:i", i=pid)
        fg_rows = db.all_(conn, "SELECT id, product_id, planned_produce_qty, balance_qty FROM prod_plan_fg WHERE plan_id=:i", i=pid)
        mat_rows = db.all_(conn, "SELECT id, product_id, override_pr_qty FROM prod_plan_material WHERE plan_id=:i", i=pid)

        order_ids = list({r["order_id"] for r in po_rows})
        item_ids = [r["order_item_id"] for r in po_rows if r["order_item_id"] is not None]
        item_qtys = {r["order_item_id"]: r["planned_qty"] for r in po_rows if r["order_item_id"] is not None}
        fg_ov = {r["product_id"]: (r["planned_produce_qty"] if r["planned_produce_qty"] is not None else r["balance_qty"]) for r in fg_rows}
        mat_ov = {r["product_id"]: r["override_pr_qty"] for r in mat_rows if r["override_pr_qty"] is not None}

        res = analyze(conn, order_ids, item_ids or None, item_qtys or None, fg_ov or None, mat_ov or None)
        if res["no_bom"]:
            raise ApiError(
                "A valid process-wise BOM is required for production of: " + ", ".join(res["no_bom"]),
                field="no_bom",
            )
        # Refresh stored FG and Material snapshots with live stock at execution time
        fg_by_prod = {r["product_id"]: r["id"] for r in fg_rows}
        for f in res["fg"]:
            fg_id = fg_by_prod.get(f["product_id"])
            if fg_id:
                db.run(
                    conn,
                    "UPDATE prod_plan_fg SET required_qty=:rq, free_stock=:fs, balance_qty=:bq, "
                    "planned_produce_qty=:pq, excess_free_qty=:eq WHERE id=:id",
                    rq=f["required_qty"], fs=f["free_stock"], bq=f["balance_qty"],
                    pq=f["planned_produce_qty"], eq=f["excess_free_qty"], id=fg_id,
                )
                f["fg_row_id"] = fg_id
        mat_by_prod = {r["product_id"]: r["id"] for r in mat_rows}
        for m in res["materials"]:
            mid_row = mat_by_prod.get(m["product_id"])
            if mid_row:
                db.run(
                    conn,
                    "UPDATE prod_plan_material SET required_qty=:rq, total_stock=:ts, blocked_qty=:bk, "
                    "free_stock=:fs, po_pending=:po, shortfall_qty=:sf, override_pr_qty=:ov WHERE id=:id",
                    rq=m["required_qty"], ts=m["total_stock"], bk=m["blocked_qty"],
                    fs=m["free_stock"], po=m["po_pending"], sf=m["shortfall_qty"],
                    ov=m["override_pr_qty"], id=mid_row,
                )
                m["mat_row_id"] = mid_row

        db.run(conn, "UPDATE prod_plan SET status='Accepted' WHERE id=:i", i=pid)
        req_no, lots = _execute_plan_rows(conn, pid, p["plan_no"], res, d.get("req_txn_type_id"))
    return jsonify({"id": pid, "plan_no": p["plan_no"], "status": "Accepted", "requisition_no": req_no, "lots": lots})


LOT_CONSUMED_QTY = """
    COALESCE((SELECT SUM(c.consumed_qty) FROM prod_lot_consumption c
              WHERE c.issue_item_id=ti.id AND c.issue_header_id=th.id
                AND c.lot_id=th.lot_id AND c.product_id=ti.product_id), 0)
"""
LOT_RETURNED_QTY = """
    COALESCE((SELECT SUM(r.qty) FROM prod_lot_return r
              WHERE r.issue_item_id=ti.id AND r.issue_header_id=th.id
                AND r.lot_id=th.lot_id AND r.product_id=ti.product_id), 0)
"""
LOT_MATERIALS_RECONCILED = f"""
    NOT EXISTS (
        SELECT 1 FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id
        WHERE th.lot_id=l.id AND th.doc_type='material_issue' AND th.approval_status='Approved'
          AND ti.qty <> ({LOT_CONSUMED_QTY} + {LOT_RETURNED_QTY})
    )
"""


# Use the same completion criteria for the plan list and the completion endpoint.
PLAN_LOTS_COMPLETE = f"""
    EXISTS (SELECT 1 FROM prod_plan_fg f WHERE f.plan_id=p.id)
    AND NOT EXISTS (
        SELECT 1 FROM prod_lot l
        WHERE l.plan_id=p.id AND l.planned_qty>0
          AND (l.status<>'Completed' OR NOT ({LOT_MATERIALS_RECONCILED}) OR l.planned_qty >
              l.rejected_qty + l.wastage_qty + COALESCE((
                  SELECT SUM(ti.qty * COALESCE(ti.factor, 1.0))
                  FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id
                  WHERE th.lot_id=l.id AND th.doc_type='material_recd'
                    AND th.approval_status='Approved'
              ), 0))
    )
    AND NOT EXISTS (
        SELECT 1 FROM prod_plan_fg f
        WHERE f.plan_id=p.id AND f.balance_qty > COALESCE((
            SELECT SUM(l.planned_qty) FROM prod_lot l
            WHERE l.plan_fg_id=f.id AND l.plan_id=p.id AND l.status='Completed'
        ), 0)
    )
"""


@require("planning", "view")
def plans():
    with db.tx() as conn:
        return jsonify(db.all_(conn, "SELECT p.id,p.plan_no,p.plan_date,p.status,p.remarks,r.req_no,"
                                     "(SELECT COUNT(*) FROM prod_plan_order WHERE plan_id=p.id) orders,"
                                     "(SELECT COUNT(*) FROM prod_lot WHERE plan_id=p.id) lots,"
                                     f"(p.status='Accepted' AND ({PLAN_LOTS_COMPLETE})) AS can_complete "
                                     "FROM prod_plan p LEFT JOIN requisition r ON r.id=p.requisition_id ORDER BY p.id DESC LIMIT 200"))


@require("planning", "view")
def lots_list():
    a = request.args
    q = (a.get("q") or "").strip()
    st = (a.get("status") or "").strip()
    plan_id = a.get("plan_id")
    where = ["1=1"]
    params = {}
    if q:
        where.append("(l.lot_no LIKE :q OR p.plan_no LIKE :q OR pr.item_name LIKE :q)")
        params["q"] = f"%{q}%"
    if st:
        where.append("l.status = :st")
        params["st"] = st
    elif not a.get("all"):
        where.append("p.status = 'Accepted' AND l.status = 'Open'")
    if plan_id:
        where.append("l.plan_id = :pl")
        params["pl"] = int(plan_id)

    with db.tx() as conn:
        rows = db.all_(
            conn,
            "SELECT l.*, p.plan_no, p.status AS plan_status, pr.item_name AS product_name "
            "FROM prod_lot l "
            "JOIN prod_plan p ON p.id=l.plan_id "
            "JOIN m_product pr ON pr.id=l.product_id "
            f"WHERE {' AND '.join(where)} "
            "ORDER BY l.id DESC LIMIT 200",
            **params,
        )
        for r in rows:
            r.update(_lot_prod_summary(conn, r))
    return jsonify(rows)


@require("planning", "view")
def lot_detail(lot_id):
    with db.tx() as conn:
        lot = db.one(
            conn,
            "SELECT l.*, p.plan_no, p.status AS plan_status, pr.item_name AS product_name "
            "FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id JOIN m_product pr ON pr.id=l.product_id WHERE l.id=:i",
            i=lot_id,
        )
        if not lot:
            raise ApiError("LOT not found", 404)
        lot.update(_lot_prod_summary(conn, lot))
        bom = db.all_(
            conn,
            "SELECT pp.seq, pr.name AS process_name, ppm.material_id, mp.item_name AS material_name, "
            "ppm.qty_per_unit, ROUND(ppm.qty_per_unit * :q, 3) AS required_qty, u.name AS uom_name "
            "FROM m_product_process pp "
            "JOIN m_process pr ON pr.id=pp.process_id "
            "JOIN m_product_process_material ppm ON ppm.product_process_id=pp.id "
            "JOIN m_product mp ON mp.id=ppm.material_id "
            "LEFT JOIN m_uom u ON u.id=ppm.uom_id "
            "WHERE pp.product_id=:p ORDER BY pp.seq, ppm.id",
            p=lot["product_id"], q=D(lot["planned_qty"]),
        )
        reservations = db.all_(
            conn,
            "SELECT sr.*, mp.item_name AS material_name "
            "FROM stock_reservation sr JOIN m_product mp ON mp.id=sr.product_id "
            "WHERE sr.plan_id=:pl ORDER BY sr.id",
            pl=lot["plan_id"],
        )
        processes = db.all_(
            conn,
            "SELECT lp.*, pr.name AS process_name, w.name AS worker_name "
            "FROM prod_lot_process lp "
            "JOIN m_process pr ON pr.id=lp.process_id "
            "LEFT JOIN m_ledger w ON w.id=lp.worker_id "
            "WHERE lp.lot_id=:l ORDER BY lp.seq, lp.id",
            l=lot_id,
        )
        qc_records = db.all_(
            conn,
            "SELECT q.*, u.full_name AS inspector_name "
            "FROM prod_lot_qc q LEFT JOIN app_user u ON u.id=q.inspector_id "
            "WHERE q.lot_id=:l ORDER BY q.id DESC",
            l=lot_id,
        )
        receipts = db.all_(
            conn,
            "SELECT th.id, th.voucher_no, th.voucher_date, th.total_qty, th.approval_status "
            "FROM txn_header th WHERE th.doc_type='material_recd' AND th.lot_id=:l ORDER BY th.id DESC",
            l=lot_id,
        )
    return jsonify({
        "lot": lot,
        "bom": bom,
        "reservations": reservations,
        "processes": processes,
        "qc_records": qc_records,
        "receipts": receipts,
    })


@require("planning", "edit")
def lot_split(lot_id):
    d = request.get_json(force=True) or {}
    split_q = D(d.get("split_qty") or 0)
    if split_q <= 0:
        raise ApiError("Split quantity must be greater than 0", field="split_qty")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Only Open LOTs can be split (current status: '{lot['status']}')")
        s = _lot_prod_summary(conn, lot)
        rem = D(s["remaining_qty"])
        if split_q >= rem:
            raise ApiError(f"Split quantity ({split_q}) must be less than Remaining Qty ({rem})", field="split_qty")
        cnt = db.scalar(conn, "SELECT COUNT(*) FROM prod_lot WHERE parent_lot_id=:p", p=lot_id) or 0
        new_lot_no = f"{lot['lot_no']}-S{cnt + 1:02d}"
        db.run(conn, "UPDATE prod_lot SET planned_qty=planned_qty-:q WHERE id=:i", q=split_q, i=lot_id)
        new_id = db.insert(conn, "prod_lot", {
            "lot_no": new_lot_no,
            "plan_id": lot["plan_id"],
            "plan_fg_id": lot["plan_fg_id"],
            "parent_lot_id": lot_id,
            "product_id": lot["product_id"],
            "planned_qty": split_q,
            "status": "Open",
        })
    return jsonify({"id": new_id, "lot_no": new_lot_no, "planned_qty": float(split_q)}), 201


@require("planning", "edit")
def lot_processes_init(lot_id):
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        existing = db.scalar(conn, "SELECT COUNT(*) FROM prod_lot_process WHERE lot_id=:l", l=lot_id)
        if not existing:
            procs = db.all_(
                conn,
                "SELECT process_id, seq FROM m_product_process WHERE product_id=:p ORDER BY seq, id",
                p=lot["product_id"],
            )
            for pr in procs:
                db.insert(conn, "prod_lot_process", {
                    "lot_id": lot_id,
                    "process_id": pr["process_id"],
                    "seq": pr["seq"],
                    "assigned_qty": lot["planned_qty"],
                    "wip_qty": lot["planned_qty"],
                    "status": "Pending",
                })
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_process_update(lot_id, pid):
    d = request.get_json(force=True) or {}
    with db.tx() as conn:
        row = db.one(conn, "SELECT * FROM prod_lot_process WHERE id=:p AND lot_id=:l FOR UPDATE", p=pid, l=lot_id)
        if not row:
            raise ApiError("LOT process not found", 404)
        comp_q = D(d.get("completed_qty") if d.get("completed_qty") is not None else row["completed_qty"])
        ass_q = D(d.get("assigned_qty") if d.get("assigned_qty") is not None else row["assigned_qty"])
        if comp_q < 0 or ass_q < 0 or comp_q > ass_q:
            raise ApiError("Completed Qty must be between 0 and Assigned Qty")
        wip_q = max(ass_q - comp_q, D(0))
        st = d.get("status") or ("Completed" if ass_q > 0 and comp_q >= ass_q else ("In Progress" if comp_q > 0 else "Pending"))
        worker_id = int(d["worker_id"]) if d.get("worker_id") else None
        db.run(
            conn,
            "UPDATE prod_lot_process SET worker_id=:w, assigned_qty=:a, completed_qty=:c, wip_qty=:wip, status=:s, remarks=:r WHERE id=:i",
            w=worker_id, a=ass_q, c=comp_q, wip=wip_q, s=st, r=(d.get("remarks") or "").strip() or None, i=pid,
        )
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_qc_create(lot_id):
    d = request.get_json(force=True) or {}
    insp = D(d.get("inspected_qty") or 0)
    passed = D(d.get("passed_qty") or 0)
    rej = D(d.get("rejected_qty") or 0)
    rew = D(d.get("rework_qty") or 0)
    wast = D(d.get("wastage_qty") or 0)
    if insp <= 0:
        raise ApiError("Inspected Qty must be greater than 0", field="inspected_qty")
    if passed < 0 or rej < 0 or rew < 0 or wast < 0:
        raise ApiError("QC quantities cannot be negative")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record QC for a '{lot['status']}' LOT")
        if rej + wast > D(_lot_prod_summary(conn, lot)["remaining_qty"]):
            raise ApiError("Rejected and wastage quantities exceed the remaining LOT output")
        qdate = (d.get("qc_date") or "")[:10] or db.scalar(conn, "SELECT CURDATE()")
        st = "Failed" if passed == 0 and (rej > 0 or wast > 0) else ("Partial" if (rej > 0 or rew > 0 or wast > 0) else "Passed")
        qid = db.insert(conn, "prod_lot_qc", {
            "lot_id": lot_id,
            "qc_date": qdate,
            "inspected_qty": insp,
            "passed_qty": passed,
            "rejected_qty": rej,
            "rework_qty": rew,
            "wastage_qty": wast,
            "status": st,
            "inspector_id": g.user["id"],
            "remarks": (d.get("remarks") or "").strip() or None,
        })
        db.run(
            conn,
            "UPDATE prod_lot SET rejected_qty=rejected_qty+:r, rework_qty=rework_qty+:rw, wastage_qty=wastage_qty+:w WHERE id=:i",
            r=rej, rw=rew, w=wast, i=lot_id,
        )
        _sync_lot_status(conn, lot_id)
    return jsonify({"id": qid, "status": st}), 201


@require("planning", "view")
def lot_reports():
    with db.tx() as conn:
        rows = db.all_(
            conn,
            "SELECT l.*, p.plan_no, pr.item_name AS product_name "
            "FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id JOIN m_product pr ON pr.id=l.product_id "
            "ORDER BY l.id DESC LIMIT 200",
        )
        summary = {"total_lots": len(rows), "open": 0, "completed": 0, "cancelled": 0, "planned": 0.0, "produced": 0.0, "rejected": 0.0, "wastage": 0.0}
        for r in rows:
            r.update(_lot_prod_summary(conn, r))
            summary["planned"] += float(r["planned_qty"])
            summary["produced"] += float(r["produced_qty"])
            summary["rejected"] += float(r["rejected_qty"])
            summary["wastage"] += float(r["wastage_qty"])
            if r["status"] == "Open":
                summary["open"] += 1
            elif r["status"] == "Completed":
                summary["completed"] += 1
            elif r["status"] == "Cancelled":
                summary["cancelled"] += 1
    return jsonify({"summary": summary, "rows": rows})


def _lot_issue_usage(conn, issue_item_id):
    usage = db.one(
        conn,
        f"SELECT {LOT_CONSUMED_QTY} AS consumed, {LOT_RETURNED_QTY} AS returned "
        "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id WHERE ti.id=:i",
        i=issue_item_id,
    )
    return D(usage["consumed"]), D(usage["returned"])


@require("planning", "view")
def lot_materials(lot_id):
    with db.tx() as conn:
        lot = db.one(
            conn,
            "SELECT l.*, p.plan_no, p.status AS plan_status, pr.item_name AS product_name "
            "FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id JOIN m_product pr ON pr.id=l.product_id WHERE l.id=:i",
            i=lot_id,
        )
        if not lot:
            raise ApiError("LOT not found", 404)
        lot.update(_lot_prod_summary(conn, lot))
        issued = db.all_(
            conn,
            "SELECT ti.id AS issue_item_id, th.id AS issue_header_id, th.voucher_no, th.voucher_date, "
            "ti.product_id, p.item_name AS material_name, ti.godown_id, g.name AS godown_name, "
            "ti.bin_no, ti.barcode, ti.batch_no, ti.qty AS issued_qty, ti.factor, ti.uom_id, u.name AS uom_name "
            "FROM txn_header th "
            "JOIN txn_item ti ON ti.header_id=th.id "
            "JOIN m_product p ON p.id=ti.product_id "
            "JOIN m_godown g ON g.id=ti.godown_id "
            "LEFT JOIN m_uom u ON u.id=ti.uom_id "
            "WHERE th.doc_type='material_issue' AND th.lot_id=:l AND th.approval_status='Approved' "
            "ORDER BY th.id DESC, ti.id",
            l=lot_id,
        )
        for it in issued:
            c_q, r_q = _lot_issue_usage(conn, it["issue_item_id"])
            it["consumed_qty"] = float(c_q)
            it["returned_qty"] = float(r_q)
            it["remaining_qty"] = float(max(D(it["issued_qty"]) - c_q - r_q, D(0)))
        consumptions = db.all_(
            conn,
            "SELECT c.*, p.item_name AS material_name, th.voucher_no AS issue_voucher_no "
            "FROM prod_lot_consumption c "
            "JOIN m_product p ON p.id=c.product_id "
            "JOIN txn_header th ON th.id=c.issue_header_id "
            "WHERE c.lot_id=:l ORDER BY c.id DESC",
            l=lot_id,
        )
        returns = db.all_(
            conn,
            "SELECT r.*, p.item_name AS material_name, g.name AS godown_name, th.voucher_no AS return_voucher_no "
            "FROM prod_lot_return r "
            "JOIN m_product p ON p.id=r.product_id "
            "JOIN m_godown g ON g.id=r.godown_id "
            "JOIN txn_header th ON th.id=r.txn_header_id "
            "WHERE r.lot_id=:l ORDER BY r.id DESC",
            l=lot_id,
        )
    return jsonify({"lot": lot, "issued": issued, "consumptions": consumptions, "returns": returns})


@require("planning", "edit")
def lot_consume(lot_id):
    d = request.get_json(force=True) or {}
    issue_item_id = int(d.get("issue_item_id") or 0)
    qty_val = D(d.get("consumed_qty") or d.get("qty") or 0)
    cdate = (d.get("consumption_date") or "")[:10]
    remarks = (d.get("remarks") or "").strip() or None
    if not issue_item_id:
        raise ApiError("Select an issued material line", field="issue_item_id")
    if not qty_val.is_finite() or qty_val <= 0 or qty_val != round(qty_val, 3):
        raise ApiError("Consumed quantity must be positive with up to three decimal places", field="consumed_qty")

    with db.tx() as conn:
        lock_stock_reservations(conn)
        lot = db.one(
            conn,
            "SELECT l.*, p.status AS plan_status FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id WHERE l.id=:i FOR UPDATE",
            i=lot_id,
        )
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["plan_status"] != "Accepted" or lot["status"] not in ("Open", "Completed"):
            raise ApiError("Consumption requires a production LOT under an Accepted Production Plan")
        it = db.one(
            conn,
            "SELECT ti.*, th.lot_id, th.approval_status, th.doc_type "
            "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
            "WHERE ti.id=:i FOR UPDATE",
            i=issue_item_id,
        )
        if not it or it["doc_type"] != "material_issue" or it["lot_id"] != lot_id or it["approval_status"] != "Approved":
            raise ApiError("Approved LOT Material Issue item not found", 404)

        c_q, r_q = _lot_issue_usage(conn, issue_item_id)
        avail = D(it["qty"]) - c_q - r_q
        if qty_val > avail:
            raise ApiError(
                f"Consumed + Returned ({c_q + r_q + qty_val}) exceeds Issued quantity ({it['qty']})",
                field="consumed_qty",
            )
        if not cdate:
            cdate = db.scalar(conn, "SELECT CURDATE()")
        cid = db.insert(conn, "prod_lot_consumption", {
            "lot_id": lot_id,
            "issue_header_id": it["header_id"],
            "issue_item_id": issue_item_id,
            "product_id": it["product_id"],
            "consumed_qty": qty_val,
            "consumption_date": cdate,
            "remarks": remarks,
            "created_by": g.user["id"],
        })
        _sync_lot_status(conn, lot_id)
    return jsonify({"id": cid}), 201


@require("planning", "edit")
def lot_return(lot_id):
    from controllers.vouchers_controller import post_stock

    d = request.get_json(force=True) or {}
    issue_item_id = int(d.get("issue_item_id") or 0)
    qty_val = D(d.get("qty") or 0)
    rdate = (d.get("return_date") or "")[:10]
    gid = int(d.get("godown_id") or 0)
    remarks = (d.get("remarks") or "").strip() or None
    if not issue_item_id:
        raise ApiError("Select an issued material line", field="issue_item_id")
    if not qty_val.is_finite() or qty_val <= 0 or qty_val != round(qty_val, 3):
        raise ApiError("Return quantity must be positive with up to three decimal places", field="qty")

    with db.tx() as conn:
        lock_stock_reservations(conn)
        lot = db.one(
            conn,
            "SELECT l.*, p.status AS plan_status FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id WHERE l.id=:i FOR UPDATE",
            i=lot_id,
        )
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["plan_status"] != "Accepted" or lot["status"] not in ("Open", "Completed"):
            raise ApiError("Material return requires a production LOT under an Accepted Production Plan")
        it = db.one(
            conn,
            "SELECT ti.*, th.lot_id, th.approval_status, th.doc_type, th.branch_id, th.party_id "
            "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
            "WHERE ti.id=:i FOR UPDATE",
            i=issue_item_id,
        )
        if not it or it["doc_type"] != "material_issue" or it["lot_id"] != lot_id or it["approval_status"] != "Approved":
            raise ApiError("Approved LOT Material Issue item not found", 404)

        c_q, r_q = _lot_issue_usage(conn, issue_item_id)
        avail = D(it["qty"]) - c_q - r_q
        if qty_val > avail:
            raise ApiError(
                f"Consumed + Returned ({c_q + r_q + qty_val}) exceeds Issued quantity ({it['qty']})",
                field="qty",
            )

        gid = gid or it["godown_id"]
        if not rdate:
            rdate = db.scalar(conn, "SELECT CURDATE()")
        tt_id = _pick_type(conn, "Material Recd", d.get("txn_type_id"))
        vno, _ = next_number(conn, tt_id, "Material Recd")
        factor = D(it.get("factor") or 1)
        prim_q = qty_val * factor

        hid = db.insert(conn, "txn_header", {
            "doc_type": "lot_material_return",
            "txn_type_id": tt_id,
            "branch_id": it["branch_id"],
            "voucher_no": vno,
            "voucher_date": rdate,
            "party_id": it["party_id"],
            "lot_id": lot_id,
            "remarks": remarks or f"Unused material return for LOT {lot['lot_no']}",
            "approval_status": "Approved",
            "total_qty": qty_val,
            "created_by": g.user["id"],
        })
        tid = db.insert(conn, "txn_item", {
            "header_id": hid,
            "line_no": 1,
            "barcode": it["barcode"],
            "godown_id": gid,
            "bin_no": it.get("bin_no") or "",
            "batch_no": it.get("batch_no") or None,
            "product_id": it["product_id"],
            "qty": qty_val,
            "uom_id": it["uom_id"],
            "factor": factor,
            "primary_qty": prim_q,
            "ref_no": lot["lot_no"],
            "description": remarks,
        })
        h_row = db.one(conn, "SELECT * FROM txn_header WHERE id=:i", i=hid)
        post_stock(conn, h_row, {"stock": 1})

        if lot["plan_status"] == "Accepted":
            res_row = db.one(
                conn,
                "SELECT id FROM stock_reservation WHERE plan_id=:pl AND product_id=:pr "
                "AND grn_item_id IS NULL ORDER BY id LIMIT 1 FOR UPDATE",
                pl=lot["plan_id"], pr=it["product_id"],
            )
            if res_row:
                db.run(
                    conn,
                    "UPDATE stock_reservation SET qty=qty+:q, active=1 WHERE id=:i",
                    q=prim_q, i=res_row["id"],
                )
            else:
                db.insert(conn, "stock_reservation", {"plan_id": lot["plan_id"], "product_id": it["product_id"], "qty": prim_q, "active": 1})

        rid = db.insert(conn, "prod_lot_return", {
            "lot_id": lot_id,
            "issue_header_id": it["header_id"],
            "issue_item_id": issue_item_id,
            "txn_header_id": hid,
            "txn_item_id": tid,
            "product_id": it["product_id"],
            "godown_id": gid,
            "bin_no": it.get("bin_no") or "",
            "barcode": it["barcode"],
            "batch_no": it.get("batch_no") or None,
            "qty": qty_val,
            "uom_id": it["uom_id"],
            "return_date": rdate,
            "remarks": remarks,
            "created_by": g.user["id"],
        })
        _sync_lot_status(conn, lot_id)
    return jsonify({"id": rid, "voucher_no": vno}), 201


@require("planning", "edit")
def lot_return_reverse(lot_id, rid):
    from controllers.vouchers_controller import unpost_stock

    with db.tx() as conn:
        lock_stock_reservations(conn)
        ret = db.one(conn, "SELECT * FROM prod_lot_return WHERE id=:r AND lot_id=:l FOR UPDATE", r=rid, l=lot_id)
        if not ret:
            raise ApiError("Return record not found", 404)
        lot = db.one(
            conn,
            "SELECT l.*, p.status AS plan_status FROM prod_lot l JOIN prod_plan p ON p.id=l.plan_id WHERE l.id=:i FOR UPDATE",
            i=lot_id,
        )
        if not lot or lot["plan_status"] != "Accepted":
            raise ApiError("Only returns under an Accepted Production Plan can be reversed")
        h_row = db.one(conn, "SELECT * FROM txn_header WHERE id=:i FOR UPDATE", i=ret["txn_header_id"])
        if h_row:
            if lot and lot["plan_status"] == "Accepted":
                ti = db.one(conn, "SELECT primary_qty FROM txn_item WHERE id=:i", i=ret["txn_item_id"])
                prim_q = D(ti["primary_qty"]) if ti else D(ret["qty"])
                res_row = db.one(
                    conn,
                    "SELECT id, qty FROM stock_reservation WHERE plan_id=:pl AND product_id=:pr "
                    "AND active=1 AND grn_item_id IS NULL ORDER BY id LIMIT 1 FOR UPDATE",
                    pl=lot["plan_id"], pr=ret["product_id"],
                )
                if res_row:
                    new_q = max(D(res_row["qty"]) - prim_q, D(0))
                    db.run(
                        conn,
                        "UPDATE stock_reservation SET qty=:q, active=:a WHERE id=:i",
                        q=new_q, a=1 if new_q > 0 else 0, i=res_row["id"],
                    )
            unpost_stock(conn, h_row)
            db.run(conn, "DELETE FROM prod_lot_return WHERE id=:r", r=rid)
            db.run(conn, "DELETE FROM txn_item WHERE header_id=:h", h=h_row["id"])
            db.run(conn, "DELETE FROM txn_header WHERE id=:h", h=h_row["id"])
            _sync_lot_status(conn, lot_id)
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_production_loss(lot_id):
    d = request.get_json(force=True) or {}
    rej = D(d.get("rejected_qty") or 0)
    wast = D(d.get("wastage_qty") or 0)
    if rej < 0 or wast < 0:
        raise ApiError("Rejected and Wastage quantities cannot be negative")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        produced = D(
            db.scalar(
                conn,
                "SELECT COALESCE(SUM(ti.qty * COALESCE(ti.factor, 1.0)), 0) "
                "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
                "WHERE th.doc_type='material_recd' AND th.lot_id=:l AND th.approval_status='Approved'",
                l=lot_id,
            )
        )
        if produced + rej + wast > D(lot["planned_qty"]):
            raise ApiError(
                f"Produced ({produced}) + Rejected ({rej}) + Wastage ({wast}) exceeds Planned Qty ({lot['planned_qty']})"
            )
        db.run(conn, "UPDATE prod_lot SET rejected_qty=:r, wastage_qty=:w WHERE id=:i", r=rej, w=wast, i=lot_id)
        _sync_lot_status(conn, lot_id)
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i", i=lot_id)
        lot.update(_lot_prod_summary(conn, lot))
    return jsonify(lot)


@require("planning", "edit")
def lot_cancel(lot_id):
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        if lot["status"] != "Open":
            raise ApiError(f"Only Open LOTs can be cancelled (current status: '{lot['status']}')")
        db.run(conn, "UPDATE prod_lot SET status='Cancelled' WHERE id=:i", i=lot_id)
    return jsonify({"ok": True, "status": "Cancelled"})


def _lot_prod_summary(conn, lot_row):
    produced = D(
        db.scalar(
            conn,
            "SELECT COALESCE(SUM(ti.qty * COALESCE(ti.factor, 1.0)), 0) "
            "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
            "WHERE th.doc_type='material_recd' AND th.lot_id=:l AND th.approval_status='Approved'",
            l=lot_row["id"],
        )
    )
    rej = D(lot_row.get("rejected_qty") or 0)
    rew = D(lot_row.get("rework_qty") or 0)
    wast = D(lot_row.get("wastage_qty") or 0)
    planned = D(lot_row["planned_qty"])
    rem = max(planned - produced - rej - wast, D(0))
    done_q = produced + rej + wast
    pct = float(min(D(100), (done_q / planned * D(100)) if planned > 0 else D(0)))
    return {
        "produced_qty": float(produced),
        "rejected_qty": float(rej),
        "rework_qty": float(rew),
        "wastage_qty": float(wast),
        "remaining_qty": float(rem),
        "progress_pct": round(pct, 1),
        "materials_reconciled": bool(db.scalar(
            conn, f"SELECT ({LOT_MATERIALS_RECONCILED}) FROM prod_lot l WHERE l.id=:i", i=lot_row["id"]
        )),
    }


def _sync_lot_status(conn, lot_id):
    lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
    if not lot or lot["status"] == "Cancelled":
        return
    s = _lot_prod_summary(conn, lot)
    new_st = "Completed" if s["remaining_qty"] <= 0 and s["materials_reconciled"] else "Open"
    if new_st != lot["status"]:
        db.run(conn, "UPDATE prod_lot SET status=:s WHERE id=:i", s=new_st, i=lot_id)


@require("planning", "view")
def plan_get(pid):
    with db.tx() as conn:
        p = db.one(conn, "SELECT p.*, r.req_no FROM prod_plan p LEFT JOIN requisition r ON r.id=p.requisition_id WHERE p.id=:i", i=pid)
        if not p:
            raise ApiError("Plan not found", 404)
        p["orders"] = db.all_(conn, "SELECT h.id,h.voucher_no FROM prod_plan_order o JOIN txn_header h ON h.id=o.order_id WHERE o.plan_id=:i", i=pid)
        p["fg"] = db.all_(conn, "SELECT f.*,pr.item_name,l.lot_no,l.status AS lot_status "
                                "FROM prod_plan_fg f JOIN m_product pr ON pr.id=f.product_id "
                                "LEFT JOIN prod_lot l ON l.plan_fg_id=f.id "
                                "WHERE f.plan_id=:i", i=pid)
        lots = db.all_(conn, "SELECT l.*, pr.item_name FROM prod_lot l JOIN m_product pr ON pr.id=l.product_id WHERE l.plan_id=:i ORDER BY l.id", i=pid)
        for l in lots:
            l.update(_lot_prod_summary(conn, l))
        p["lots"] = lots
        p["materials"] = db.all_(conn, "SELECT f.*,pr.item_name FROM prod_plan_material f JOIN m_product pr ON pr.id=f.product_id WHERE f.plan_id=:i", i=pid)
    return jsonify(p)


@require("planning", "delete")
def plan_cancel(pid):
    with db.tx() as conn:
        p = db.one(conn, "SELECT * FROM prod_plan WHERE id=:i FOR UPDATE", i=pid)
        if not p or p["status"] not in ("Draft", "Accepted"):
            raise ApiError("Only draft or accepted plans can be cancelled")
        if p["requisition_id"] and db.scalar(conn, "SELECT COUNT(*) FROM txn_item x JOIN requisition_item ri ON ri.id=x.req_item_id "
                                                   "WHERE ri.requisition_id=:r", r=p["requisition_id"]):
            raise ApiError("Purchase orders were already raised from this plan's requisition", 409)
        db.run(conn, "UPDATE stock_reservation SET active=0 WHERE plan_id=:i", i=pid)
        db.run(conn, "UPDATE prod_plan SET status='Cancelled' WHERE id=:i", i=pid)
        if p["requisition_id"]:
            db.run(conn, "UPDATE requisition SET status='Cancelled' WHERE id=:r", r=p["requisition_id"])
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_production_loss(lot_id):
    d = request.get_json(force=True) or {}
    rej = D(d.get("rejected_qty") or 0)
    wast = D(d.get("wastage_qty") or 0)
    if rej < 0 or wast < 0:
        raise ApiError("Rejected and Wastage quantities cannot be negative")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        produced = D(
            db.scalar(
                conn,
                "SELECT COALESCE(SUM(ti.qty * COALESCE(ti.factor, 1.0)), 0) "
                "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
                "WHERE th.doc_type='material_recd' AND th.lot_id=:l AND th.approval_status='Approved'",
                l=lot_id,
            )
        )
        if produced + rej + wast > D(lot["planned_qty"]):
            raise ApiError(
                f"Produced ({produced}) + Rejected ({rej}) + Wastage ({wast}) exceeds Planned Qty ({lot['planned_qty']})"
            )
        db.run(conn, "UPDATE prod_lot SET rejected_qty=:r, wastage_qty=:w WHERE id=:i", r=rej, w=wast, i=lot_id)
        _sync_lot_status(conn, lot_id)
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i", i=lot_id)
        lot.update(_lot_prod_summary(conn, lot))
    return jsonify(lot)


@require("planning", "edit")
def lot_cancel(lot_id):
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        if lot["status"] != "Open":
            raise ApiError(f"Only Open LOTs can be cancelled (current status: '{lot['status']}')")
        db.run(conn, "UPDATE prod_lot SET status='Cancelled' WHERE id=:i", i=lot_id)
    return jsonify({"ok": True, "status": "Cancelled"})


@require("planning", "edit")
def plan_complete(pid):
    with db.tx() as conn:
        lock_stock_reservations(conn)
        p = db.one(conn, "SELECT id, status FROM prod_plan WHERE id=:i FOR UPDATE", i=pid)
        if not p:
            raise ApiError("Production Plan not found", 404)
        if p["status"] == "Completed":
            return jsonify({"ok": True})
        if p["status"] != "Accepted":
            raise ApiError("Only accepted plans can be completed")

        # Hold LOTs stable while checking receipts and closing the plan.
        db.all_(conn, "SELECT id FROM prod_lot WHERE plan_id=:i FOR UPDATE", i=pid)
        if not db.scalar(conn, f"SELECT ({PLAN_LOTS_COMPLETE}) FROM prod_plan p WHERE p.id=:i", i=pid):
            raise ApiError("Account for the required output and reconcile all issued materials across all LOTs before completing the plan", 409)

        db.run(conn, "UPDATE stock_reservation SET active=0 WHERE plan_id=:i AND active=1", i=pid)
        db.run(conn, "UPDATE prod_plan SET status='Completed' WHERE id=:i", i=pid)
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_production_loss(lot_id):
    d = request.get_json(force=True) or {}
    rej = D(d.get("rejected_qty") or 0)
    wast = D(d.get("wastage_qty") or 0)
    if rej < 0 or wast < 0:
        raise ApiError("Rejected and Wastage quantities cannot be negative")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        produced = D(
            db.scalar(
                conn,
                "SELECT COALESCE(SUM(ti.qty * COALESCE(ti.factor, 1.0)), 0) "
                "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
                "WHERE th.doc_type='material_recd' AND th.lot_id=:l AND th.approval_status='Approved'",
                l=lot_id,
            )
        )
        if produced + rej + wast > D(lot["planned_qty"]):
            raise ApiError(
                f"Produced ({produced}) + Rejected ({rej}) + Wastage ({wast}) exceeds Planned Qty ({lot['planned_qty']})"
            )
        db.run(conn, "UPDATE prod_lot SET rejected_qty=:r, wastage_qty=:w WHERE id=:i", r=rej, w=wast, i=lot_id)
        _sync_lot_status(conn, lot_id)
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i", i=lot_id)
        lot.update(_lot_prod_summary(conn, lot))
    return jsonify(lot)


@require("planning", "edit")
def lot_cancel(lot_id):
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        if lot["status"] != "Open":
            raise ApiError(f"Only Open LOTs can be cancelled (current status: '{lot['status']}')")
        db.run(conn, "UPDATE prod_lot SET status='Cancelled' WHERE id=:i", i=lot_id)
    return jsonify({"ok": True, "status": "Cancelled"})


# ------------------------------------------------------------------ requisition for PO
REQ_LIST = """SELECT r.id,r.req_no,r.req_date,r.source,r.status,r.remarks,p.plan_no,
 (SELECT COUNT(*) FROM requisition_item WHERE requisition_id=r.id) line_count,
 (SELECT COALESCE(SUM(qty),0) FROM requisition_item WHERE requisition_id=r.id) qty,
 (SELECT COALESCE(SUM(x.qty),0) FROM txn_item x JOIN requisition_item ri ON ri.id=x.req_item_id
    JOIN txn_header xh ON xh.id=x.header_id WHERE ri.requisition_id=r.id AND xh.approval_status<>'Rejected') ordered
 FROM requisition r LEFT JOIN prod_plan p ON p.id=r.plan_id"""


@require("requisition", "view")
def req_list():
    st = request.args.get("status")
    with db.tx() as conn:
        return jsonify(db.all_(conn, REQ_LIST + (" WHERE r.status=:s" if st else "") + " ORDER BY r.id DESC LIMIT 200", **({"s": st} if st else {})))


@require("requisition", "view")
def req_get(rid):
    with db.tx() as conn:
        r = db.one(conn, REQ_LIST + " WHERE r.id=:i", i=rid)
        if not r:
            raise ApiError("Requisition not found", 404)
        r["items"] = db.all_(conn, "SELECT ri.id,ri.product_id,ri.qty,ri.godown_id,g.name AS `godown_id__label`,ri.required_date,ri.remark,p.item_name `product_id__label`,u.name uom,"
                                   "(SELECT COALESCE(SUM(x.qty * COALESCE(x.factor, 1.0)),0) FROM txn_item x JOIN txn_header xh ON xh.id=x.header_id "
                                   " WHERE x.req_item_id=ri.id AND xh.approval_status<>'Rejected') ordered "
                                   "FROM requisition_item ri JOIN m_product p ON p.id=ri.product_id JOIN m_uom u ON u.id=p.uom_id "
                                   "LEFT JOIN m_godown g ON g.id=ri.godown_id "
                                   "WHERE ri.requisition_id=:i", i=rid)
    return jsonify(r)


@require("requisition", "create")
def req_suggest():
    """Items whose projected stock (free + open PO + open requisition) is below minimum level."""
    out = []
    with db.tx() as conn:
        for p in db.all_(conn, "SELECT p.id,p.item_name,p.min_stock,u.name uom FROM m_product p JOIN m_uom u ON u.id=p.uom_id "
                               "WHERE p.active=1 AND p.min_stock>0"):
            free = D(free_stock(conn, p["id"]))
            po = _po_pending(conn, p["id"])
            rq = D(db.scalar(conn, "SELECT COALESCE(SUM(ri.qty),0) - COALESCE((SELECT SUM(x.qty) FROM txn_item x JOIN txn_header xh ON xh.id=x.header_id "
                                   "JOIN requisition_item r2 ON r2.id=x.req_item_id JOIN requisition rq2 ON rq2.id=r2.requisition_id "
                                   "WHERE r2.product_id=:p AND rq2.status='Open' AND xh.approval_status<>'Rejected'),0) "
                                   "FROM requisition_item ri JOIN requisition r ON r.id=ri.requisition_id WHERE ri.product_id=:p AND r.status='Open'", p=p["id"]))
            proj = free + po + max(rq, D(0))
            if proj < D(p["min_stock"]):
                out.append({"product_id": p["id"], "product_id__label": p["item_name"], "uom": p["uom"], "qty": _f(D(p["min_stock"]) - proj),
                            "remark": f"Min {p['min_stock']}, free {_f(free)}, on order {_f(po + max(rq, D(0)))}"})
    return jsonify(out)

def _save_req(conn, payload, rid=None):
    items = [i for i in payload.get("items") or [] if i.get("product_id") and D(i.get("qty")) > 0]
    if not items:
        raise ApiError("Add at least one item with a quantity")
    if rid:
        r = db.one(conn, "SELECT * FROM requisition WHERE id=:i FOR UPDATE", i=rid)
        if not r or r["source"] != "Manual" or r["status"] != "Open":
            raise ApiError("Only open, manual requisitions can be edited")
        if db.scalar(conn, "SELECT COUNT(*) FROM txn_item x JOIN requisition_item ri ON ri.id=x.req_item_id WHERE ri.requisition_id=:r", r=rid):
            raise ApiError("Purchase orders already use this requisition", 409)
        db.run(conn, "DELETE FROM requisition_item WHERE requisition_id=:r", r=rid)
        db.run(conn, "UPDATE requisition SET remarks=:m, req_date=:d WHERE id=:r", m=(payload.get("remarks") or "").strip() or None,
               d=(payload.get("req_date") or "")[:10] or db.scalar(conn, "SELECT CURDATE()"), r=rid)
    else:
        no, _ = next_number(conn, _pick_type(conn, "Requisition", payload.get("txn_type_id")), "Requisition")
        rid = db.insert(conn, "requisition", {"req_no": no, "req_date": (payload.get("req_date") or "")[:10] or db.scalar(conn, "SELECT CURDATE()"),
                                              "source": "Manual", "remarks": (payload.get("remarks") or "").strip() or None,
                                              "txn_type_id": _pick_type(conn, "Requisition", payload.get("txn_type_id")), "created_by": g.user["id"]})
    for i in items:
        db.insert(conn, "requisition_item", {
            "requisition_id": rid,
            "product_id": int(i["product_id"]),
            "qty": D(i["qty"]),
            "godown_id": int(i["godown_id"]) if i.get("godown_id") else None,
            "required_date": str(i["required_date"])[:10] if i.get("required_date") else None,
            "remark": (i.get("remark") or "").strip() or None,
        })
    return rid


@require("requisition", "create")
def req_create():
    with db.tx() as conn:
        rid = _save_req(conn, request.get_json(force=True) or {})
    return req_get(rid)


@require("requisition", "edit")
def req_update(rid):
    with db.tx() as conn:
        _save_req(conn, request.get_json(force=True) or {}, rid)
    return req_get(rid)


@require("requisition", "edit")
def req_close(rid):
    with db.tx() as conn:
        db.run(conn, "UPDATE requisition SET status='Closed', close_mode='Manual' WHERE id=:i AND status='Open'", i=rid)
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_production_loss(lot_id):
    d = request.get_json(force=True) or {}
    rej = D(d.get("rejected_qty") or 0)
    wast = D(d.get("wastage_qty") or 0)
    if rej < 0 or wast < 0:
        raise ApiError("Rejected and Wastage quantities cannot be negative")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        produced = D(
            db.scalar(
                conn,
                "SELECT COALESCE(SUM(ti.qty * COALESCE(ti.factor, 1.0)), 0) "
                "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
                "WHERE th.doc_type='material_recd' AND th.lot_id=:l AND th.approval_status='Approved'",
                l=lot_id,
            )
        )
        if produced + rej + wast > D(lot["planned_qty"]):
            raise ApiError(
                f"Produced ({produced}) + Rejected ({rej}) + Wastage ({wast}) exceeds Planned Qty ({lot['planned_qty']})"
            )
        db.run(conn, "UPDATE prod_lot SET rejected_qty=:r, wastage_qty=:w WHERE id=:i", r=rej, w=wast, i=lot_id)
        _sync_lot_status(conn, lot_id)
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i", i=lot_id)
        lot.update(_lot_prod_summary(conn, lot))
    return jsonify(lot)


@require("planning", "edit")
def lot_cancel(lot_id):
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        if lot["status"] != "Open":
            raise ApiError(f"Only Open LOTs can be cancelled (current status: '{lot['status']}')")
        db.run(conn, "UPDATE prod_lot SET status='Cancelled' WHERE id=:i", i=lot_id)
    return jsonify({"ok": True, "status": "Cancelled"})


@require("requisition", "delete")
def req_delete(rid):
    with db.tx() as conn:
        r = db.one(conn, "SELECT * FROM requisition WHERE id=:i", i=rid)
        if not r or r["source"] != "Manual":
            raise ApiError("Only manual requisitions can be deleted")
        if db.scalar(conn, "SELECT COUNT(*) FROM txn_item x JOIN requisition_item ri ON ri.id=x.req_item_id WHERE ri.requisition_id=:r", r=rid):
            raise ApiError("Purchase orders already use this requisition", 409)
        db.run(conn, "DELETE FROM requisition WHERE id=:i", i=rid)
    return jsonify({"ok": True})


@require("planning", "edit")
def lot_production_loss(lot_id):
    d = request.get_json(force=True) or {}
    rej = D(d.get("rejected_qty") or 0)
    wast = D(d.get("wastage_qty") or 0)
    if rej < 0 or wast < 0:
        raise ApiError("Rejected and Wastage quantities cannot be negative")
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        produced = D(
            db.scalar(
                conn,
                "SELECT COALESCE(SUM(ti.qty * COALESCE(ti.factor, 1.0)), 0) "
                "FROM txn_item ti JOIN txn_header th ON th.id=ti.header_id "
                "WHERE th.doc_type='material_recd' AND th.lot_id=:l AND th.approval_status='Approved'",
                l=lot_id,
            )
        )
        if produced + rej + wast > D(lot["planned_qty"]):
            raise ApiError(
                f"Produced ({produced}) + Rejected ({rej}) + Wastage ({wast}) exceeds Planned Qty ({lot['planned_qty']})"
            )
        db.run(conn, "UPDATE prod_lot SET rejected_qty=:r, wastage_qty=:w WHERE id=:i", r=rej, w=wast, i=lot_id)
        _sync_lot_status(conn, lot_id)
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i", i=lot_id)
        lot.update(_lot_prod_summary(conn, lot))
    return jsonify(lot)


@require("planning", "edit")
def lot_cancel(lot_id):
    with db.tx() as conn:
        lot = db.one(conn, "SELECT * FROM prod_lot WHERE id=:i FOR UPDATE", i=lot_id)
        if not lot:
            raise ApiError("LOT not found", 404)
        if lot["status"] != "Open":
            raise ApiError(f"Cannot record consumption for a '{lot['status']}' LOT")
        if lot["status"] != "Open":
            raise ApiError(f"Only Open LOTs can be cancelled (current status: '{lot['status']}')")
        db.run(conn, "UPDATE prod_lot SET status='Cancelled' WHERE id=:i", i=lot_id)
    return jsonify({"ok": True, "status": "Cancelled"})
