-- Bukuma Cacao schema for Supabase PostgreSQL.
-- This creates tables and indexes only; import business data separately.

CREATE TABLE IF NOT EXISTS suppliers (
  id BIGSERIAL PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  contact VARCHAR(100),
  phone VARCHAR(30),
  address VARCHAR(255),
  active SMALLINT NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);

CREATE TABLE IF NOT EXISTS users (
  id BIGSERIAL PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  full_name VARCHAR(150) NOT NULL,
  role VARCHAR(20) NOT NULL CHECK (role IN ('admin','staff','supplier','customer')),
  supplier_id BIGINT NULL REFERENCES suppliers(id),
  email VARCHAR(254) NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Runtime migration also adds this column for existing deployments.
ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(254);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
  token_hash CHAR(64) PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  expires_at TIMESTAMPTZ NOT NULL,
  used_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_created
  ON password_reset_tokens(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS items (
  id BIGSERIAL PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  sku VARCHAR(50) NULL,
  product_family VARCHAR(150) NULL,
  pack_grams INT NULL,
  gram_cost NUMERIC(10,4) NULL,
  packaging_cost NUMERIC(10,2) NULL,
  markup_percent NUMERIC(7,2) NULL,
  reference_grams INT NULL,
  reference_price NUMERIC(10,2) NULL,
  manual_pack_price NUMERIC(10,2) NULL,
  gram_price NUMERIC(12,4) NULL,
  image_url TEXT NULL,
  category VARCHAR(20) NOT NULL CHECK (category IN ('raw','finished')),
  unit VARCHAR(20) NOT NULL DEFAULT 'g',
  price NUMERIC(10,2) NOT NULL DEFAULT 0,
  cost NUMERIC(10,2) NOT NULL DEFAULT 0,
  stock NUMERIC(12,3) NOT NULL DEFAULT 0 CHECK (stock >= 0),
  reorder_level NUMERIC(12,3) NOT NULL DEFAULT 0,
  active SMALLINT NOT NULL DEFAULT 1 CHECK (active IN (0,1))
);
CREATE INDEX IF NOT EXISTS idx_items_sku ON items(sku);
CREATE INDEX IF NOT EXISTS idx_items_active_category ON items(active, category);

CREATE TABLE IF NOT EXISTS app_settings (
  setting_key VARCHAR(64) PRIMARY KEY,
  setting_value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_movements (
  id BIGSERIAL PRIMARY KEY,
  item_id BIGINT NOT NULL REFERENCES items(id),
  change_qty NUMERIC(12,3) NOT NULL,
  reason VARCHAR(255) NOT NULL,
  ref VARCHAR(50),
  user_id BIGINT NULL REFERENCES users(id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_stock_movements_item_created
  ON stock_movements(item_id, created_at);

CREATE TABLE IF NOT EXISTS orders (
  id BIGSERIAL PRIMARY KEY,
  customer_id BIGINT NULL REFERENCES users(id),
  customer_name VARCHAR(150),
  sale_type VARCHAR(20) NOT NULL DEFAULT 'walk-in'
    CHECK (sale_type IN ('reservation','walk-in')),
  channel VARCHAR(20) NOT NULL CHECK (channel IN ('online','walk-in','pos')),
  status VARCHAR(20) NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','ready','completed','cancelled')),
  gcash_reference VARCHAR(80) NULL,
  payment_method VARCHAR(20) NOT NULL DEFAULT 'cash',
  payment_status VARCHAR(20) NOT NULL DEFAULT 'unpaid' CHECK (payment_status IN ('unpaid','paid')),
  total NUMERIC(12,2) NOT NULL DEFAULT 0,
  delivery_phone VARCHAR(40),
  delivery_address VARCHAR(500),
  shipping_fee NUMERIC(12,2) NOT NULL DEFAULT 0,
  shipping_fee_confirmed SMALLINT NOT NULL DEFAULT 1 CHECK (shipping_fee_confirmed IN (0,1)),
  tracking_number VARCHAR(80),
  note VARCHAR(300),
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  completed_at TIMESTAMPTZ NULL
);
ALTER TABLE orders ADD COLUMN IF NOT EXISTS sale_type VARCHAR(20) NOT NULL DEFAULT 'walk-in';
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_completed_at ON orders(completed_at);
CREATE INDEX IF NOT EXISTS idx_orders_customer_id ON orders(customer_id);

CREATE TABLE IF NOT EXISTS order_items (
  id BIGSERIAL PRIMARY KEY,
  order_id BIGINT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  item_id BIGINT NOT NULL REFERENCES items(id),
  qty NUMERIC(12,3) NOT NULL,
  price NUMERIC(10,2) NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
  id BIGSERIAL PRIMARY KEY,
  supplier_id BIGINT NOT NULL REFERENCES suppliers(id),
  status VARCHAR(20) NOT NULL DEFAULT 'ordered'
    CHECK (status IN ('ordered','delivered','received','cancelled')),
  total NUMERIC(12,2) NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  delivered_at TIMESTAMPTZ NULL,
  received_at TIMESTAMPTZ NULL
);

CREATE TABLE IF NOT EXISTS purchase_items (
  id BIGSERIAL PRIMARY KEY,
  purchase_id BIGINT NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
  item_id BIGINT NOT NULL REFERENCES items(id),
  qty NUMERIC(12,3) NOT NULL,
  unit_cost NUMERIC(10,2) NOT NULL
);

CREATE TABLE IF NOT EXISTS sale_deletion_audit (
  id BIGSERIAL PRIMARY KEY,
  order_id BIGINT NOT NULL UNIQUE,
  admin_id BIGINT NOT NULL,
  deleted_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  restore_stock SMALLINT NOT NULL CHECK (restore_stock IN (0,1)),
  reason VARCHAR(250) NOT NULL,
  sale_snapshot TEXT NOT NULL
);

CREATE OR REPLACE VIEW v_low_stock WITH (security_invoker=true) AS
  SELECT id, name, category, unit, stock, reorder_level
  FROM items WHERE active=1 AND stock <= reorder_level;

CREATE OR REPLACE VIEW v_sales_by_item WITH (security_invoker=true) AS
  SELECT DATE(o.completed_at) AS sale_date, i.id AS item_id, i.name,
         SUM(oi.qty) AS qty_sold, SUM(oi.qty*oi.price) AS revenue,
         SUM(oi.qty*(oi.price-i.cost)) AS gross_profit
  FROM order_items oi
  JOIN orders o ON o.id=oi.order_id
  JOIN items i ON i.id=oi.item_id
  WHERE o.status='completed'
  GROUP BY DATE(o.completed_at), i.id, i.name;
