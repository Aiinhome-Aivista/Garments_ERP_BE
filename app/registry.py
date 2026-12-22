"""
Master registry.  ONE dict describes every master: its table, fields, child grids, hierarchy.
The generic CRUD API (masters.py) and the React forms (via /api/meta) are both driven from this,
so when the next set of metadata arrives you add an entry here and the screen + API exist.

Field types: text, textarea, int, decimal, date, bool, select, ref, attrs (product attribute panel)
Field keys : name, label, type, required, options, ref, filter, show_if, default, list, readonly, help
"""

LEDGER_TYPES = ["General", "Customer", "Supplier", "Broker", "Salesman", "Jobworker",
                "Transporter", "Purchase", "Sales", "Discount"]
TAX_TYPES = ["CGST", "SGST", "IGST", "TDS", "TCS"]
GST_REGISTRATION_TYPES = ["Registered Dealer", "Unregistered Dealer", "Composite Dealer"]

# Predefined "Type of transaction" list from the metadata document (+ 'Requisition', added because the
# Requisition for PO needs its own number series).
TXN_KINDS = ["Sales order", "Challan", "Sales", "Purchase Order", "GRN", "Purchase", "Sales Return",
             "Purchase Return", "JOB Card generation", "Production Plan", "Production Order",
             "Material Issue", "Material Recd", "Receipt", "Payment", "Journal", "stock journal",
             "Requisition", "General Material Issue", "General Material Receipt"]

CUSTOMER_ONLY = {"ledger_type": ["Customer"]}


def T(name, label, **kw):
    return dict(name=name, label=label, type="text", **kw)


MASTERS = {
    # ---------------------------------------------------------------- basics
    "generic_type": dict(
        table="m_generic_type", label="Generic Master Types", hidden=True, quick_add=True, group="Basics",
        icon="button", fields=[T("name", "Type Name", required=True, list=True)]),
    "generic": dict(
        table="m_generic", label="Generic Masters", group="Basics", icon="button", quick_add=True,
        help="Sizes, colours, parts, patterns, sleeves, collections. Pick a type, or type a new one to add it.",
        fields=[
            T("name", "Name", list=True),
            dict(name="type_id", label="Type", type="ref", ref="generic_type", required=True, list=True, quick_add=True),
        ]),
    "uom": dict(
        table="m_uom", label="Units of Measure", group="Basics", icon="tape", quick_add=True,
        fields=[T("name", "UOM Name", required=True, list=True),
                dict(name="decimals", label="Decimals", type="int", default=0, list=True),
                dict(name="allow_fraction", label="Allow Fractional Quantity", type="bool", default=False, list=True)]),
    "branch": dict(
        table="m_branch", label="Branches", group="Basics", icon="factory",
        fields=[T("name", "Branch Name", required=True, list=True),
                T("address", "Address"), T("gstin", "GSTIN", list=True), T("state", "State", list=True),
                T("pincode", "Pincode"), T("contact_person", "Contact Person"),
                T("mobile", "Mobile", list=True), T("email", "Email ID"),
                dict(name="default_party_id", label="Default Company Party", type="ref", ref="ledger", list=True)]),
    "godown": dict(
        table="m_godown", label="Godowns / Storage", group="Basics", icon="rack", hierarchical=True,
        fields=[T("name", "Name", required=True, list=True),
                dict(name="branch_id", label="Branch", type="ref", ref="branch", list=True)]),
    "process": dict(
        table="m_process", label="Processes", group="Production", icon="needle", quick_add=True,
        fields=[T("name", "Process Name", required=True, list=True)]),
    "machine": dict(
        table="m_machine", label="Machines", group="Production", icon="machine",
        fields=[T("name", "Machine Name", required=True, list=True)]),
    "bom": dict(
        table="m_bom", label="BOM Master", group="Production", icon="layers", label_col="bom_no", hook="bom",
        help="Bill of Materials: Define components and raw materials required to manufacture a finished garment.",
        fields=[
            dict(name="bom_no", label="BOM No.", type="readonly", default="", list=True, unique=True),
            dict(name="bom_name", label="BOM Name", type="text", required=True, list=True),
            dict(name="product_id", label="Components of", type="ref", ref="product", required=True, list=True),
            dict(name="batch_qty", label="Quantity", type="decimal", default=1, required=True, list=True),
            dict(name="uom_id", label="UOM", type="ref", ref="uom", required=True, list=True),
            T("remarks", "Remarks"),
        ],
        children=[dict(
            key="items", table="m_bom_item", fk="bom_id", label="BOM Components",
            order="seq", seq_col="seq",
            fields=[
                dict(name="material_id", label="Item", type="ref", ref="product", required=True),
                dict(name="godown_id", label="Godown", type="ref", ref="godown"),
                dict(name="item_type", label="Type of Item", type="text"),
                dict(name="qty_per_unit", label="Quantity", type="decimal", default=0, required=True),
                dict(name="rate", label="Rate", type="decimal", default=0),
                dict(name="wastage_pct", label="Rate (%)", type="decimal", default=0),
                T("remarks", "Remarks"),
            ])],
    ),

    # ---------------------------------------------------------------- products
    "product_category": dict(
        table="m_product_category", label="Product Categories", group="Products", icon="hanger",
        help="e.g. FG, RM, Consumables. Define attributes; List attributes pull from a generic master type.",
        fields=[T("name", "Category Name", required=True, list=True)],
        children=[dict(
            key="attributes", table="m_product_category_attr", fk="category_id", label="Attribute Definition",
            order="attr_no", seq_col="attr_no",
            fields=[T("label", "Attribute Label", required=True),
                    dict(name="mode", label="Manual / List", type="select", options=["List", "Manual"], default="List", required=True),
                    dict(name="generic_type_id", label="Connected Master", type="ref", ref="generic_type",
                         show_if={"mode": ["List"]})])]),
    "product_group": dict(
        table="m_product_group", label="Product Groups", group="Products", icon="shirt", hierarchical=True,
        quick_add=True, fields=[T("name", "Name", required=True, list=True)]),
    "product": dict(
        table="m_product", label="Products", group="Products", icon="shirt", label_col="item_name", hook="product",
        help="The item name (SKU) is built from the product name and its attribute values.",
        fields=[
            dict(name="product_type", label="Product Type", type="radio",
                 options=["Finished", "Semi-Finished", "Others"], default="Finished", required=True, list=True, full=True),
            dict(name="name", label="Product Name", type="text", list=True),
            dict(name="item_name", label="Item Name (sku)", type="readonly", list=True, unique=True, required=True),
            dict(name="category_id", label="Category", type="ref", ref="product_category", required=True, list=True),
            dict(name="group_id", label="Group", type="ref", ref="product_group", list=True),
            dict(name="uom_id", label="UOM", type="ref", ref="uom", required=True, list=True),
            dict(name="barcode", label="Barcode", type="readonly", list=True, help="Generated on first save"),
            dict(name="attr_values", label="Attributes", type="attrs", depends="category_id"),
            dict(name="default_sales_ledger_id", label="Default Sales Ledger", type="ref", ref="ledger", filter={"ledger_type": "Sales"}),
            dict(name="default_purchase_ledger_id", label="Default Purchase Ledger", type="ref", ref="ledger", filter={"ledger_type": "Purchase"}),
            dict(name="gst_type", label="GST Type", type="select", options=["Flat", "Slab"], default="Flat", no_empty=True, list=True),
            dict(name="gst_rate", label="Gst Rate %", type="decimal", default=0, show_if={"gst_type": ["Flat"]}),
            T("hsn_code", "HSN Code"),
            dict(name="package_qty", label="Package Qty", type="decimal"),
            dict(name="min_stock", label="Minimum Stock Level", type="decimal",
                 help="Used by 'Requisition for PO' to suggest re-orders"),
            dict(name="enable_batch", label="Enable Batch", type="toggle", default=0,
                 help="Track stock batch-wise"),
        ],
        children=[
            dict(key="gst_slabs", table="m_product_gst_slab", fk="product_id", label="GST Slabs (Amount / Price Range Based)",
                 fields=[dict(name="min_price", label="Minimum Amount", type="decimal", default=0, required=True),
                         dict(name="max_price", label="Maximum Amount", type="decimal"),
                         dict(name="gst_rate", label="GST Percentage (%)", type="decimal", default=0, required=True)]),
            dict(key="alternate_uoms", table="m_product_uom", fk="product_id", label="Alternate Units of Measurement (Multi-UOM)",
                 fields=[dict(name="uom_id", label="Alternate UOM", type="ref", ref="uom", required=True),
                         dict(name="conversion_factor", label="Conversion Factor", type="decimal", default=1, required=True)]),
            dict(key="customers", table="m_product_customer", fk="product_id", label="Connected Customers",
                 fields=[dict(name="customer_id", label="Customer", type="ref", ref="ledger",
                              filter={"ledger_type": "Customer"}, required=True),
                         T("customer_item_name", "Customer Item Name")]),
            dict(key="processes", table="m_product_process", fk="product_id", label="Process Definition with BOM",
                 order="seq", seq_col="seq",
                 fields=[dict(name="process_id", label="Process", type="ref", ref="process", required=True),
                         dict(name="components_of_id", label="Components of", type="ref", ref="product"),
                         dict(name="uom_id", label="Unit of Manufacture", type="ref", ref="uom"),
                         dict(name="material_id", label="Material to Issue", type="ref", ref="product"),
                         T("part_name", "Part Name"),
                         dict(name="qty", label="Qty / Unit", type="decimal", default=0),
                         dict(name="process_rate", label="Process Rate", type="decimal", default=0),
                         dict(name="out_status", label="Status", type="select", options=["WIP", "FP"], default="WIP"),
                         dict(name="overhead_pct", label="Overhead %", type="decimal", default=0)]),
        ]),
    "pricelist": dict(
        table="m_pricelist", label="Price Lists", group="Products", icon="tag",
        fields=[T("name", "Price List Name", required=True, list=True)],
        children=[dict(key="items", table="m_pricelist_item", fk="pricelist_id", label="Items",
                       fields=[dict(name="product_id", label="Item Name", type="ref", ref="product", required=True),
                               dict(name="rate", label="Rate", type="decimal", default=0),
                               dict(name="disc_pct", label="Disc %", type="decimal", default=0),
                               dict(name="disc_amt", label="Disc in Amt", type="decimal", default=0)])]),

    # ---------------------------------------------------------------- accounts
    "ledger_group": dict(
        table="m_ledger_group", label="Ledger Groups", group="Accounts", icon="book", hierarchical=True,
        fields=[T("name", "Name", required=True, list=True),
                dict(name="category", label="Category", type="select", required=True, list=True,
                     options=["Asset", "Liability", "Income", "Expense"])]),
    "ledger_account": dict(
        table="m_ledger_account", label="Ledger A/c", group="Accounts", icon="book", quick_add=True,
        fields=[T("name", "Ledger A/c Name", required=True, list=True)]),
    "ledger": dict(
        table="m_ledger", label="Ledgers (parties)", group="Accounts", icon="users", hook="ledger",
        fields=[
            T("name", "Ledger Name", required=True, list=True),
            dict(name="ledger_type", label="Ledger Type", type="select", options=LEDGER_TYPES, default="General", required=True, list=True),
            dict(name="ledger_group_id", label="Ledger Parent (group)", type="ref", ref="ledger_group"),
            dict(name="ledger_account_id", label="Ledger A/c", type="ref", ref="ledger_account", list=True),
            T("address", "Address"), T("country", "Country", default="India", list=True), T("city", "City", list=True), T("state", "State", list=True),
            T("pincode", "Pincode"), T("gstin", "GSTIN"),
            dict(name="gst_registration_type", label="GST Registration Type", type="select", options=GST_REGISTRATION_TYPES),
            T("pan_no", "PAN No"),
            T("contact_person", "Contact Person"), T("mobile", "Mobile", list=True), T("email", "Email ID"),
            dict(name="tax_type", label="Tax Type", type="select", options=[""] + TAX_TYPES),
            dict(name="broker_id", label="Broker Name", type="ref", ref="ledger", filter={"ledger_type": "Broker"}, show_if=CUSTOMER_ONLY),
            dict(name="salesman_id", label="Salesman Name", type="ref", ref="ledger", filter={"ledger_type": "Salesman"}, show_if=CUSTOMER_ONLY),
            dict(name="brokerage_rate", label="Brokerage Rate %", type="decimal", show_if=CUSTOMER_ONLY),
            dict(name="cash_discount", label="Cash Discount %", type="decimal", show_if=CUSTOMER_ONLY),
            dict(name="transporter_id", label="Transporter Name", type="ref", ref="ledger", filter={"ledger_type": "Transporter"}, show_if=CUSTOMER_ONLY),
        ],
        children=[dict(key="discounts", table="m_ledger_discount", fk="ledger_id", label="Discount Structure",
                       show_if=CUSTOMER_ONLY,
                       fields=[dict(name="product_group_id", label="Product Group", type="ref", ref="product_group", required=True),
                               dict(name="disc_pct", label="Discount %", type="decimal", default=0),
                               dict(name="pricelist_id", label="Price List", type="ref", ref="pricelist"),
                               dict(name="applicable_date", label="Applicable Date", type="date")])]),

    # ---------------------------------------------------------------- system
    "txn_type": dict(
        table="m_txn_type", label="Transaction Types", group="System", icon="ticket", hook="txn_type",
        help="Number series per branch. 'Max number' is maintained automatically.",
        fields=[T("name", "Name", required=True, list=True),
                dict(name="txn_kind", label="Type of Transaction", type="select", options=TXN_KINDS, required=True, list=True),
                dict(name="branch_id", label="Branch", type="ref", ref="branch", list=True),
                dict(name="start_date", label="Starting Date", type="date"),
                T("prefix", "Prefix", list=True), T("suffix", "Suffix"),
                dict(name="start_number", label="Start Number", type="int", default=1),
                dict(name="max_number", label="Max Number (Auto)", type="readonly", list=True)],
        children=[dict(key="terms", table="m_txn_type_terms", fk="txn_type_id", label="Terms & Conditions",
                       order="sl_no", seq_col="sl_no",
                       fields=[dict(name="caption", label="Caption", type="text", required=True),
                               dict(name="description", label="Description", type="textarea", required=True)])]),
}

DEFAULT_LABEL_COL = "name"

# Left-menu structure for masters (vouchers/reports are added on the frontend from /api/meta)
MASTER_GROUPS = ["Basics", "Products", "Accounts", "Production", "System"]


def label_col(key):
    return MASTERS[key].get("label_col", DEFAULT_LABEL_COL)


def field_names(key):
    return {f["name"] for f in MASTERS[key]["fields"]} | {"id", "active"}


def public_registry():
    """Registry as sent to the browser (no hooks, no table names)."""
    
    db_kinds = TXN_KINDS
    try:
        from app.db import engine
        from sqlalchemy import text
        with engine().begin() as c:
            rows = c.execute(text("SELECT DISTINCT txn_kind FROM m_txn_type WHERE txn_kind IS NOT NULL ORDER BY txn_kind")).fetchall()
            if rows:
                db_kinds = [r[0] for r in rows]
    except Exception:
        pass

    out = {}
    for k, m in MASTERS.items():
        out[k] = {kk: vv for kk, vv in m.items() if kk not in ("table", "hook")}
        out[k]["key"] = k
        out[k]["label_col"] = label_col(k)
        if "children" in m:
            out[k]["children"] = [{kk: vv for kk, vv in c.items() if kk not in ("table", "fk")} for c in m["children"]]
        
        if k == "txn_type":
            new_fields = []
            for f in out[k].get("fields", []):
                nf = dict(f)
                if nf.get("name") == "txn_kind":
                    nf["options"] = db_kinds
                new_fields.append(nf)
            out[k]["fields"] = new_fields

    return out
