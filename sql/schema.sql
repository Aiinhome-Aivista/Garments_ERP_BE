-- Garment ERP schema (MySQL 8 / MariaDB 10.5+). InnoDB, utf8mb4.
-- Every master has: id, active, created_at.  Hierarchical masters have parent_id.

-- ---------------------------------------------------------------- generic
CREATE TABLE IF NOT EXISTS m_generic_type (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_generic (
  id INT AUTO_INCREMENT PRIMARY KEY,
  type_id INT NOT NULL,
  name VARCHAR(120) NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_generic (type_id, name),
  FOREIGN KEY (type_id) REFERENCES m_generic_type(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_uom (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(40) NOT NULL UNIQUE,
  decimals TINYINT NOT NULL DEFAULT 0,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_branch (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  address VARCHAR(255),
  gstin VARCHAR(20),
  state VARCHAR(60),
  pincode VARCHAR(10),
  contact_person VARCHAR(80),
  mobile VARCHAR(20),
  email VARCHAR(120),
  default_party_id INT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (default_party_id) REFERENCES m_ledger(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_godown (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL,
  parent_id INT NULL,
  branch_id INT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_godown (branch_id, name),
  FOREIGN KEY (parent_id) REFERENCES m_godown(id),
  FOREIGN KEY (branch_id) REFERENCES m_branch(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_process (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_machine (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- accounts
CREATE TABLE IF NOT EXISTS m_ledger_group (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  parent_id INT NULL,
  category VARCHAR(20) NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (parent_id) REFERENCES m_ledger_group(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_ledger_account (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_pricelist (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- products
CREATE TABLE IF NOT EXISTS m_product_category (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product_category_attr (
  id INT AUTO_INCREMENT PRIMARY KEY,
  category_id INT NOT NULL,
  attr_no INT NOT NULL,
  label VARCHAR(60) NOT NULL,
  mode VARCHAR(10) NOT NULL DEFAULT 'List',        -- List | Manual
  generic_type_id INT NULL,                        -- connected master when mode=List
  FOREIGN KEY (category_id) REFERENCES m_product_category(id) ON DELETE CASCADE,
  FOREIGN KEY (generic_type_id) REFERENCES m_generic_type(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product_group (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  parent_id INT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (parent_id) REFERENCES m_product_group(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- ledger master (parties etc.)
CREATE TABLE IF NOT EXISTS m_ledger (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL UNIQUE,
  ledger_group_id INT NULL,
  ledger_account_id INT NULL,
  ledger_type VARCHAR(20) NOT NULL DEFAULT 'General',
  address VARCHAR(255),
  country VARCHAR(100) NULL,
  city VARCHAR(80),
  state VARCHAR(60),
  pincode VARCHAR(10),
  gstin VARCHAR(20),
  gst_registration_type VARCHAR(40) NULL,
  pan_no VARCHAR(12),
  contact_person VARCHAR(80),
  mobile VARCHAR(20),
  email VARCHAR(120),
  tax_type VARCHAR(10) NULL,                       -- CGST/SGST/IGST/TDS/TCS
  broker_id INT NULL,
  salesman_id INT NULL,
  brokerage_rate DECIMAL(6,2) NULL,
  cash_discount DECIMAL(6,2) NULL,
  transporter_id INT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_ledger_type (ledger_type),
  FOREIGN KEY (ledger_group_id) REFERENCES m_ledger_group(id),
  FOREIGN KEY (ledger_account_id) REFERENCES m_ledger_account(id),
  FOREIGN KEY (broker_id) REFERENCES m_ledger(id),
  FOREIGN KEY (salesman_id) REFERENCES m_ledger(id),
  FOREIGN KEY (transporter_id) REFERENCES m_ledger(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_ledger_discount (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ledger_id INT NOT NULL,
  product_group_id INT NULL,
  disc_pct DECIMAL(6,2) NOT NULL DEFAULT 0,
  pricelist_id INT NULL,
  applicable_date DATE NULL,
  FOREIGN KEY (ledger_id) REFERENCES m_ledger(id) ON DELETE CASCADE,
  FOREIGN KEY (product_group_id) REFERENCES m_product_group(id),
  FOREIGN KEY (pricelist_id) REFERENCES m_pricelist(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  item_name VARCHAR(255) NOT NULL UNIQUE,          -- SKU code, generated from name + attributes
  category_id INT NOT NULL,
  group_id INT NULL,
  uom_id INT NOT NULL,
  barcode VARCHAR(20) NULL UNIQUE,
  attr_values JSON NULL,
  default_sales_ledger_id INT NULL,
  default_purchase_ledger_id INT NULL,
  gst_type VARCHAR(10) NOT NULL DEFAULT 'Flat',
  gst_rate DECIMAL(5,2) NOT NULL DEFAULT 0,
  hsn_code VARCHAR(12),
  package_qty DECIMAL(12,3) NULL,
  min_stock DECIMAL(14,3) NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_product_cat (category_id),
  FOREIGN KEY (category_id) REFERENCES m_product_category(id),
  FOREIGN KEY (group_id) REFERENCES m_product_group(id),
  FOREIGN KEY (uom_id) REFERENCES m_uom(id),
  FOREIGN KEY (default_sales_ledger_id) REFERENCES m_ledger(id),
  FOREIGN KEY (default_purchase_ledger_id) REFERENCES m_ledger(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product_gst_slab (
  id INT AUTO_INCREMENT PRIMARY KEY,
  product_id INT NOT NULL,
  min_price DECIMAL(12,2) NOT NULL DEFAULT 0.00,
  max_price DECIMAL(12,2) NULL,
  gst_rate DECIMAL(5,2) NOT NULL DEFAULT 0.00,
  KEY ix_product_gst_slab_product (product_id),
  FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product_customer (
  id INT AUTO_INCREMENT PRIMARY KEY,
  product_id INT NOT NULL,
  customer_id INT NOT NULL,
  customer_item_name VARCHAR(200),
  FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE CASCADE,
  FOREIGN KEY (customer_id) REFERENCES m_ledger(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product_process (
  id INT AUTO_INCREMENT PRIMARY KEY,
  product_id INT NOT NULL,
  seq INT NOT NULL DEFAULT 0,
  process_id INT NOT NULL,
  components_of_id INT NULL,                        -- finished item/sub-assembly this process belongs to
  uom_id INT NULL,                                  -- unit of manufacture
  material_id INT NULL,                             -- material to issue (a product, legacy fallback)
  part_name VARCHAR(100),
  qty DECIMAL(14,4) NOT NULL DEFAULT 0,             -- per unit of finished product
  process_rate DECIMAL(12,2) NOT NULL DEFAULT 0,
  out_status VARCHAR(4) NOT NULL DEFAULT 'WIP',     -- WIP | FP
  overhead_pct DECIMAL(6,2) NOT NULL DEFAULT 0,
  FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE CASCADE,
  FOREIGN KEY (process_id) REFERENCES m_process(id),
  FOREIGN KEY (components_of_id) REFERENCES m_product(id) ON DELETE CASCADE,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id) ON DELETE SET NULL,
  FOREIGN KEY (material_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_product_process_material (
  id INT AUTO_INCREMENT PRIMARY KEY,
  product_process_id INT NOT NULL,
  material_id INT NOT NULL,
  godown_id INT NULL,
  item_type VARCHAR(80) NULL,
  qty_per_unit DECIMAL(14,4) NOT NULL DEFAULT 0,
  uom_id INT NOT NULL,
  rate DECIMAL(12,2) NOT NULL DEFAULT 0.00,
  rate_pct DECIMAL(6,2) NOT NULL DEFAULT 0.00,
  seq INT NOT NULL DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (product_process_id) REFERENCES m_product_process(id) ON DELETE CASCADE,
  FOREIGN KEY (material_id) REFERENCES m_product(id),
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE SET NULL,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- bill of materials (BOM) master
CREATE TABLE IF NOT EXISTS m_bom (
  id INT AUTO_INCREMENT PRIMARY KEY,
  bom_no VARCHAR(60) NOT NULL UNIQUE,
  bom_name VARCHAR(120) NULL,
  product_id INT NOT NULL,                          -- Finished Good
  batch_qty DECIMAL(14,4) NOT NULL DEFAULT 1.0000,  -- Manufacturing Quantity
  uom_id INT NOT NULL,
  remarks VARCHAR(500) NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  KEY ix_bom_product (product_id),
  KEY ix_bom_uom (uom_id),
  FOREIGN KEY (product_id) REFERENCES m_product(id),
  FOREIGN KEY (uom_id) REFERENCES m_uom(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_bom_item (
  id INT AUTO_INCREMENT PRIMARY KEY,
  bom_id INT NOT NULL,
  seq INT NOT NULL DEFAULT 0,
  material_id INT NOT NULL,                         -- Raw Material / Component
  godown_id INT NULL,
  item_type VARCHAR(60) NULL,
  qty_per_unit DECIMAL(14,4) NOT NULL DEFAULT 0.0000,
  uom_id INT NOT NULL,
  rate DECIMAL(14,2) NOT NULL DEFAULT 0.00,
  wastage_pct DECIMAL(6,2) NOT NULL DEFAULT 0.00,   -- Rate (%)
  remarks VARCHAR(255) NULL,
  KEY ix_bom_item_bom (bom_id),
  KEY ix_bom_item_material (material_id),
  KEY ix_bom_item_godown (godown_id),
  KEY ix_bom_item_uom (uom_id),
  FOREIGN KEY (bom_id) REFERENCES m_bom(id) ON DELETE CASCADE,
  FOREIGN KEY (material_id) REFERENCES m_product(id),
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE SET NULL,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_pricelist_item (
  id INT AUTO_INCREMENT PRIMARY KEY,
  pricelist_id INT NOT NULL,
  product_id INT NOT NULL,
  rate DECIMAL(14,2) NOT NULL DEFAULT 0,
  disc_pct DECIMAL(6,2) NOT NULL DEFAULT 0,
  disc_amt DECIMAL(14,2) NOT NULL DEFAULT 0,
  FOREIGN KEY (pricelist_id) REFERENCES m_pricelist(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- transaction types
CREATE TABLE IF NOT EXISTS m_txn_type (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(120) NOT NULL UNIQUE,
  parent_id INT NULL,
  branch_id INT NULL,
  txn_kind VARCHAR(30) NOT NULL,
  start_date DATE NULL,
  prefix VARCHAR(20) DEFAULT '',
  suffix VARCHAR(20) DEFAULT '',
  start_number INT NOT NULL DEFAULT 1,
  max_number INT NOT NULL DEFAULT 0,               -- last used number, maintained by backend
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_txn_kind (txn_kind),
  FOREIGN KEY (parent_id) REFERENCES m_txn_type(id),
  FOREIGN KEY (branch_id) REFERENCES m_branch(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS m_txn_type_terms (
  id INT AUTO_INCREMENT PRIMARY KEY,
  txn_type_id INT NOT NULL,
  sl_no INT NOT NULL DEFAULT 0,
  description VARCHAR(500) NOT NULL,
  FOREIGN KEY (txn_type_id) REFERENCES m_txn_type(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- users
CREATE TABLE IF NOT EXISTS app_role (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(60) NOT NULL UNIQUE,
  permissions JSON NOT NULL,                        -- {"*": ["*"]} or {"sales_order": ["view","create"]}
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS app_user (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(60) NOT NULL UNIQUE,
  full_name VARCHAR(100) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  role_id INT NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  last_login TIMESTAMP NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (role_id) REFERENCES app_role(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS api_client (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(80) NOT NULL,
  key_prefix VARCHAR(12) NOT NULL,
  key_hash CHAR(64) NOT NULL UNIQUE,
  active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- LOT and its planning tables must exist before voucher headers.
CREATE TABLE IF NOT EXISTS prod_plan (
  id INT AUTO_INCREMENT PRIMARY KEY,
  plan_no VARCHAR(60) NOT NULL UNIQUE,
  plan_date DATE NOT NULL,
  status VARCHAR(12) NOT NULL DEFAULT 'Accepted',   -- Draft | Accepted | Completed | Cancelled
  remarks VARCHAR(500) NULL,
  txn_type_id INT NULL,
  requisition_id INT NULL,
  idempotency_key VARCHAR(64) NULL UNIQUE,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_plan_fg (
  id INT AUTO_INCREMENT PRIMARY KEY,
  plan_id INT NOT NULL,
  product_id INT NOT NULL,
  required_qty DECIMAL(16,3) NOT NULL,
  free_stock DECIMAL(16,3) NOT NULL,
  balance_qty DECIMAL(16,3) NOT NULL,
  planned_produce_qty DECIMAL(16,3) NULL,
  excess_free_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_no VARCHAR(60) NOT NULL UNIQUE,
  plan_id INT NOT NULL,
  plan_fg_id INT NOT NULL,
  parent_lot_id INT NULL,
  product_id INT NOT NULL,
  planned_qty DECIMAL(16,3) NOT NULL,
  order_tagged_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  free_stock_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Open',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_lot_plan (plan_id),
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (plan_fg_id) REFERENCES prod_plan_fg(id) ON DELETE CASCADE,
  FOREIGN KEY (parent_lot_id) REFERENCES prod_lot(id) ON DELETE SET NULL,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- vouchers
CREATE TABLE IF NOT EXISTS txn_header (
  id INT AUTO_INCREMENT PRIMARY KEY,
  doc_type VARCHAR(30) NOT NULL,                    -- sales_order, challan, sales, ...
  order_type VARCHAR(20) NOT NULL DEFAULT 'Customer Order',
  txn_type_id INT NOT NULL,
  branch_id INT NOT NULL,
  voucher_no VARCHAR(60) NOT NULL,
  voucher_date DATE NOT NULL,
  party_id INT NOT NULL,
  salesman_id INT NULL,
  broker_id INT NULL,
  retailer_name VARCHAR(150) NULL,
  remarks VARCHAR(500) NULL,
  approval_status VARCHAR(10) NOT NULL DEFAULT 'Pending',
  approver_id INT NULL,
  approver_name VARCHAR(100) NULL,
  approved_at DATETIME NULL,
  total_qty DECIMAL(16,3) NOT NULL DEFAULT 0,
  total_product_value DECIMAL(16,2) NOT NULL DEFAULT 0,
  total_value DECIMAL(16,2) NOT NULL DEFAULT 0,
  packing_list_id INT NULL,                         -- sales invoice -> challan
  lot_id INT NULL,                                  -- material issue -> prod_lot
  ref_voucher_id INT NULL,                          -- returns -> original invoice
  ref_doc_no VARCHAR(60) NULL,                      -- party document no
  ref_doc_date DATE NULL,
  -- logistics updation (sales invoice)
  einvoice_no VARCHAR(80) NULL, einvoice_date DATE NULL,
  eway_bill_no VARCHAR(80) NULL, eway_bill_date DATE NULL,
  courier_slip_no VARCHAR(80) NULL, courier_slip_date DATE NULL,
  transporter_id INT NULL,
  transporter_cn_no VARCHAR(80) NULL, transporter_cn_date DATE NULL,
  freight_amount DECIMAL(14,2) NULL,
  source_channel VARCHAR(20) NOT NULL DEFAULT 'ui',  -- ui | api
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_voucher (txn_type_id, voucher_no),
  KEY ix_hdr_doc (doc_type, voucher_date),
  KEY ix_hdr_party (party_id),
  FOREIGN KEY (txn_type_id) REFERENCES m_txn_type(id),
  FOREIGN KEY (branch_id) REFERENCES m_branch(id),
  FOREIGN KEY (party_id) REFERENCES m_ledger(id),
  CONSTRAINT fk_hdr_lot FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS requisition (
  id INT AUTO_INCREMENT PRIMARY KEY,
  req_no VARCHAR(60) NOT NULL UNIQUE,
  req_date DATE NOT NULL,
  source VARCHAR(10) NOT NULL DEFAULT 'Manual',     -- Planning | Manual
  plan_id INT NULL,
  status VARCHAR(12) NOT NULL DEFAULT 'Open',       -- Open | Closed | Cancelled
  close_mode VARCHAR(10) NULL,                      -- Manual | Auto
  remarks VARCHAR(500) NULL,
  txn_type_id INT NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS requisition_item (
  id INT AUTO_INCREMENT PRIMARY KEY,
  requisition_id INT NOT NULL,
  product_id INT NOT NULL,
  qty DECIMAL(16,3) NOT NULL,
  godown_id INT NULL,
  required_date DATE NULL,
  remark VARCHAR(255) NULL,
  FOREIGN KEY (requisition_id) REFERENCES requisition(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES m_product(id),
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS txn_item (
  id INT AUTO_INCREMENT PRIMARY KEY,
  header_id INT NOT NULL,
  line_no INT NOT NULL,
  barcode VARCHAR(40) NULL,
  godown_id INT NULL,
  bin_no VARCHAR(40) NULL,
  product_id INT NOT NULL,
  description VARCHAR(500) NULL,
  customer_item_name VARCHAR(200) NULL,
  qty DECIMAL(16,3) NOT NULL,
  pricelist_id INT NULL,
  rate DECIMAL(14,2) NOT NULL DEFAULT 0,
  disc_pct DECIMAL(6,2) NOT NULL DEFAULT 0,
  disc_amt DECIMAL(14,2) NOT NULL DEFAULT 0,
  net_amount DECIMAL(16,2) NOT NULL DEFAULT 0,
  gst_rate DECIMAL(6,2) NOT NULL DEFAULT 0,
  delivery_date DATE NULL,
  salesman_id INT NULL,
  broker_id INT NULL,
  retailer_name VARCHAR(150) NULL,
  src_header_id INT NULL,                           -- SO / PO / GRN this line was picked from
  src_item_id INT NULL,
  req_item_id INT NULL,                             -- requisition line (PO)
  ref_no VARCHAR(60) NULL,                          -- order no carried down the chain (SO no / PO no)
  indent_no VARCHAR(60) NULL,                       -- requisition / indent no
  KEY ix_item_hdr (header_id),
  KEY ix_item_src (src_item_id),
  KEY ix_item_req (req_item_id),
  KEY ix_item_barcode (barcode),
  FOREIGN KEY (header_id) REFERENCES txn_header(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS txn_ledger (
  id INT AUTO_INCREMENT PRIMARY KEY,
  header_id INT NOT NULL,
  line_no INT NOT NULL,
  ledger_id INT NOT NULL,
  rate DECIMAL(14,4) NOT NULL DEFAULT 0,
  rate_in VARCHAR(8) NOT NULL DEFAULT 'percent',    -- percent | value
  rate_on VARCHAR(24) NOT NULL DEFAULT 'auto',      -- auto | total_qty | total_product_value | current_subtotal | net_value
  gst_position VARCHAR(16) NOT NULL DEFAULT 'after_gst', -- before_gst | after_gst
  amount DECIMAL(16,2) NOT NULL DEFAULT 0,
  FOREIGN KEY (header_id) REFERENCES txn_header(id) ON DELETE CASCADE,
  FOREIGN KEY (ledger_id) REFERENCES m_ledger(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS txn_terms (
  id INT AUTO_INCREMENT PRIMARY KEY,
  header_id INT NOT NULL,
  kind VARCHAR(10) NOT NULL DEFAULT 'terms',        -- terms | payment
  sl_no INT NOT NULL,
  description VARCHAR(500) NOT NULL,
  FOREIGN KEY (header_id) REFERENCES txn_header(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- stock
CREATE TABLE IF NOT EXISTS stock_ledger (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  header_id INT NOT NULL,
  item_id INT NOT NULL,
  txn_date DATE NOT NULL,
  product_id INT NOT NULL,
  barcode VARCHAR(40) NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NOT NULL DEFAULT '',
  qty DECIMAL(16,3) NOT NULL,                       -- + in, - out
  plan_id INT NULL,
  allocation_tag VARCHAR(20) NULL,                  -- ORDER | FREE_STOCK
  KEY ix_stock_bc (barcode, godown_id, bin_no),
  KEY ix_stock_prod (product_id),
  KEY ix_stock_hdr (header_id),
  KEY ix_stock_plan (plan_id),
  FOREIGN KEY (header_id) REFERENCES txn_header(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- production planning
CREATE TABLE IF NOT EXISTS prod_plan_order (
  id INT AUTO_INCREMENT PRIMARY KEY,
  plan_id INT NOT NULL,
  order_id INT NOT NULL,
  order_item_id INT NULL,
  product_id INT NULL,
  pending_qty_at_plan_time DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  planned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  KEY ix_ppo_order_item (order_item_id),
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (order_id) REFERENCES txn_header(id),
  FOREIGN KEY (order_item_id) REFERENCES txn_item(id) ON DELETE SET NULL,
  FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_process (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  process_id INT NOT NULL,
  seq INT NOT NULL DEFAULT 1,
  worker_id INT NULL,
  assigned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  completed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wip_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Pending',
  started_at DATETIME NULL,
  completed_at DATETIME NULL,
  remarks VARCHAR(500) NULL,
  KEY ix_plp_lot (lot_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (process_id) REFERENCES m_process(id),
  FOREIGN KEY (worker_id) REFERENCES m_ledger(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_qc (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  qc_date DATE NOT NULL,
  inspected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  passed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Passed',
  inspector_id INT NULL,
  remarks VARCHAR(500) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plq_lot (lot_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_consumption (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  issue_header_id INT NOT NULL,
  issue_item_id INT NOT NULL,
  product_id INT NOT NULL,
  consumed_qty DECIMAL(16,3) NOT NULL,
  consumption_date DATE NOT NULL,
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plc_lot (lot_id),
  KEY ix_plc_issue_item (issue_item_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_return (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  issue_header_id INT NOT NULL,
  issue_item_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  product_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NOT NULL DEFAULT '',
  barcode VARCHAR(60) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  uom_id INT NOT NULL,
  return_date DATE NOT NULL,
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plr_lot (lot_id),
  KEY ix_plr_issue_item (issue_item_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (product_id) REFERENCES m_product(id),
  FOREIGN KEY (godown_id) REFERENCES m_godown(id),
  FOREIGN KEY (uom_id) REFERENCES m_uom(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_plan_material (
  id INT AUTO_INCREMENT PRIMARY KEY,
  plan_id INT NOT NULL,
  product_id INT NOT NULL,
  required_qty DECIMAL(16,3) NOT NULL,
  total_stock DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  blocked_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  free_stock DECIMAL(16,3) NOT NULL,
  po_pending DECIMAL(16,3) NOT NULL,
  shortfall_qty DECIMAL(16,3) NOT NULL,
  override_pr_qty DECIMAL(16,3) NULL,
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_no VARCHAR(60) NOT NULL UNIQUE,
  plan_id INT NOT NULL,
  plan_fg_id INT NOT NULL,
  parent_lot_id INT NULL,
  product_id INT NOT NULL,
  planned_qty DECIMAL(16,3) NOT NULL,
  rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Open',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_lot_plan (plan_id),
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (plan_fg_id) REFERENCES prod_plan_fg(id) ON DELETE CASCADE,
  FOREIGN KEY (parent_lot_id) REFERENCES prod_lot(id) ON DELETE SET NULL,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_process (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  process_id INT NOT NULL,
  seq INT NOT NULL DEFAULT 1,
  worker_id INT NULL,
  assigned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  completed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wip_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Pending',
  started_at DATETIME NULL,
  completed_at DATETIME NULL,
  remarks VARCHAR(500) NULL,
  KEY ix_plp_lot (lot_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (process_id) REFERENCES m_process(id),
  FOREIGN KEY (worker_id) REFERENCES m_ledger(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_qc (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  qc_date DATE NOT NULL,
  inspected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  passed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Passed',
  inspector_id INT NULL,
  remarks VARCHAR(500) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plq_lot (lot_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_consumption (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  issue_header_id INT NOT NULL,
  issue_item_id INT NOT NULL,
  product_id INT NOT NULL,
  consumed_qty DECIMAL(16,3) NOT NULL,
  consumption_date DATE NOT NULL,
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plc_lot (lot_id),
  KEY ix_plc_issue_item (issue_item_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_return (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  issue_header_id INT NOT NULL,
  issue_item_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  product_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NOT NULL DEFAULT '',
  barcode VARCHAR(60) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  uom_id INT NOT NULL,
  return_date DATE NOT NULL,
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plr_lot (lot_id),
  KEY ix_plr_issue_item (issue_item_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (product_id) REFERENCES m_product(id),
  FOREIGN KEY (godown_id) REFERENCES m_godown(id),
  FOREIGN KEY (uom_id) REFERENCES m_uom(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS stock_reservation (
  id INT AUTO_INCREMENT PRIMARY KEY,
  plan_id INT NOT NULL,
  product_id INT NOT NULL,
  qty DECIMAL(16,3) NOT NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  grn_item_id INT NULL,
  KEY ix_res_prod (product_id, active),
  UNIQUE KEY uq_res_grn_item (grn_item_id),
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES m_product(id),
  CONSTRAINT fk_res_grn_item FOREIGN KEY (grn_item_id) REFERENCES txn_item(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_no VARCHAR(60) NOT NULL UNIQUE,
  plan_id INT NOT NULL,
  plan_fg_id INT NOT NULL,
  parent_lot_id INT NULL,
  product_id INT NOT NULL,
  planned_qty DECIMAL(16,3) NOT NULL,
  rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Open',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_lot_plan (plan_id),
  FOREIGN KEY (plan_id) REFERENCES prod_plan(id) ON DELETE CASCADE,
  FOREIGN KEY (plan_fg_id) REFERENCES prod_plan_fg(id) ON DELETE CASCADE,
  FOREIGN KEY (parent_lot_id) REFERENCES prod_lot(id) ON DELETE SET NULL,
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_process (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  process_id INT NOT NULL,
  seq INT NOT NULL DEFAULT 1,
  worker_id INT NULL,
  assigned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  completed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wip_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Pending',
  started_at DATETIME NULL,
  completed_at DATETIME NULL,
  remarks VARCHAR(500) NULL,
  KEY ix_plp_lot (lot_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (process_id) REFERENCES m_process(id),
  FOREIGN KEY (worker_id) REFERENCES m_ledger(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_qc (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  qc_date DATE NOT NULL,
  inspected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  passed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rejected_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  rework_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  wastage_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  status VARCHAR(20) NOT NULL DEFAULT 'Passed',
  inspector_id INT NULL,
  remarks VARCHAR(500) NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plq_lot (lot_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_consumption (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  issue_header_id INT NOT NULL,
  issue_item_id INT NOT NULL,
  product_id INT NOT NULL,
  consumed_qty DECIMAL(16,3) NOT NULL,
  consumption_date DATE NOT NULL,
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plc_lot (lot_id),
  KEY ix_plc_issue_item (issue_item_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (product_id) REFERENCES m_product(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS prod_lot_return (
  id INT AUTO_INCREMENT PRIMARY KEY,
  lot_id INT NOT NULL,
  issue_header_id INT NOT NULL,
  issue_item_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  product_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NOT NULL DEFAULT '',
  barcode VARCHAR(60) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  uom_id INT NOT NULL,
  return_date DATE NOT NULL,
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  KEY ix_plr_lot (lot_id),
  KEY ix_plr_issue_item (issue_item_id),
  FOREIGN KEY (lot_id) REFERENCES prod_lot(id) ON DELETE CASCADE,
  FOREIGN KEY (issue_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (issue_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id),
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id),
  FOREIGN KEY (product_id) REFERENCES m_product(id),
  FOREIGN KEY (godown_id) REFERENCES m_godown(id),
  FOREIGN KEY (uom_id) REFERENCES m_uom(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------- sampling
CREATE TABLE IF NOT EXISTS sample_order (
  id INT AUTO_INCREMENT PRIMARY KEY,
  sample_no VARCHAR(60) NOT NULL UNIQUE,
  sample_date DATE NOT NULL,
  branch_id INT NULL,
  designer_id INT NULL,
  sample_name VARCHAR(150) NOT NULL,
  design_no VARCHAR(80) NULL,
  target_qty DECIMAL(16,3) NOT NULL DEFAULT 1.000,
  received_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  uom_id INT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'Open',
  remarks VARCHAR(500) NULL,
  created_by INT NULL,
  approved_by INT NULL,
  approved_at DATETIME NULL,
  finished_product_id INT NULL,
  created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_sample_date (sample_date),
  KEY ix_sample_designer (designer_id),
  FOREIGN KEY (branch_id) REFERENCES m_branch(id) ON DELETE SET NULL,
  FOREIGN KEY (designer_id) REFERENCES m_ledger(id) ON DELETE SET NULL,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id) ON DELETE SET NULL,
  FOREIGN KEY (finished_product_id) REFERENCES m_product(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS sample_material_issue (
  id INT AUTO_INCREMENT PRIMARY KEY,
  sample_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  material_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NULL,
  barcode VARCHAR(40) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  consumed_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  returned_qty DECIMAL(16,3) NOT NULL DEFAULT 0.000,
  uom_id INT NOT NULL,
  issue_date DATE NOT NULL,
  remarks VARCHAR(255) NULL,
  created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_smi_sample (sample_id),
  KEY ix_smi_hdr (txn_header_id),
  FOREIGN KEY (sample_id) REFERENCES sample_order(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id) ON DELETE RESTRICT,
  FOREIGN KEY (material_id) REFERENCES m_product(id) ON DELETE RESTRICT,
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE RESTRICT,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS sample_receipt (
  id INT AUTO_INCREMENT PRIMARY KEY,
  sample_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  product_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NULL,
  barcode VARCHAR(40) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  uom_id INT NOT NULL,
  receipt_date DATE NOT NULL,
  remarks VARCHAR(255) NULL,
  created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_sr_sample (sample_id),
  KEY ix_sr_hdr (txn_header_id),
  FOREIGN KEY (sample_id) REFERENCES sample_order(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id) ON DELETE RESTRICT,
  FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE RESTRICT,
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE RESTRICT,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS sample_material_return (
  id INT AUTO_INCREMENT PRIMARY KEY,
  sample_id INT NOT NULL,
  issue_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  material_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NULL,
  barcode VARCHAR(40) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  uom_id INT NOT NULL,
  return_date DATE NOT NULL,
  remarks VARCHAR(255) NULL,
  created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_smr_sample (sample_id),
  KEY ix_smr_issue (issue_id),
  KEY ix_smr_hdr (txn_header_id),
  FOREIGN KEY (sample_id) REFERENCES sample_order(id) ON DELETE RESTRICT,
  FOREIGN KEY (issue_id) REFERENCES sample_material_issue(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id) ON DELETE RESTRICT,
  FOREIGN KEY (material_id) REFERENCES m_product(id) ON DELETE RESTRICT,
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE RESTRICT,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS sample_receipt (
  id INT AUTO_INCREMENT PRIMARY KEY,
  sample_id INT NOT NULL,
  txn_header_id INT NOT NULL,
  txn_item_id INT NOT NULL,
  product_id INT NOT NULL,
  godown_id INT NOT NULL,
  bin_no VARCHAR(40) NULL,
  barcode VARCHAR(40) NOT NULL,
  batch_no VARCHAR(60) NULL,
  qty DECIMAL(16,3) NOT NULL,
  uom_id INT NOT NULL,
  receipt_date DATE NOT NULL,
  remarks VARCHAR(255) NULL,
  created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_sr_sample (sample_id),
  KEY ix_sr_hdr (txn_header_id),
  FOREIGN KEY (sample_id) REFERENCES sample_order(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_header_id) REFERENCES txn_header(id) ON DELETE RESTRICT,
  FOREIGN KEY (txn_item_id) REFERENCES txn_item(id) ON DELETE RESTRICT,
  FOREIGN KEY (product_id) REFERENCES m_product(id) ON DELETE RESTRICT,
  FOREIGN KEY (godown_id) REFERENCES m_godown(id) ON DELETE RESTRICT,
  FOREIGN KEY (uom_id) REFERENCES m_uom(id) ON DELETE RESTRICT
) ENGINE=InnoDB;
