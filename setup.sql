-- Bukuma Cacao: Integrated Sales, Inventory, and Customer Ordering System
-- MySQL 8 / MariaDB 10.4+ (XAMPP). Safe to import more than once: it never drops the database.
CREATE DATABASE IF NOT EXISTS bukuma_cacao CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE bukuma_cacao;

CREATE TABLE IF NOT EXISTS suppliers (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  contact VARCHAR(100), phone VARCHAR(30), address VARCHAR(255)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  full_name VARCHAR(150) NOT NULL,
  role ENUM('admin','staff','supplier','customer') NOT NULL,
  supplier_id INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (supplier_id) REFERENCES suppliers(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  sku VARCHAR(50) NULL,
  product_family VARCHAR(150) NULL,
  pack_grams INT NULL,
  gram_cost DECIMAL(10,4) NULL,
  packaging_cost DECIMAL(10,2) NULL,
  markup_percent DECIMAL(7,2) NULL,
  reference_grams INT NULL,
  reference_price DECIMAL(10,2) NULL,
  manual_pack_price DECIMAL(10,2) NULL,
  gram_price DECIMAL(12,4) NULL,
  image_url TEXT NULL,
  category ENUM('raw','finished') NOT NULL,
  unit VARCHAR(20) NOT NULL DEFAULT 'g',
  price DECIMAL(10,2) NOT NULL DEFAULT 0,
  cost DECIMAL(10,2) NOT NULL DEFAULT 0,
  stock DECIMAL(12,3) NOT NULL DEFAULT 0,
  reorder_level DECIMAL(12,3) NOT NULL DEFAULT 0,
  active TINYINT(1) NOT NULL DEFAULT 1,
  CHECK (stock >= 0),
  INDEX idx_items_sku (sku)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS app_settings (
  setting_key VARCHAR(64) PRIMARY KEY,
  setting_value TEXT NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS stock_movements (
  id INT AUTO_INCREMENT PRIMARY KEY,
  item_id INT NOT NULL,
  change_qty DECIMAL(12,3) NOT NULL,
  reason VARCHAR(255) NOT NULL,
  ref VARCHAR(50),
  user_id INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (item_id) REFERENCES items(id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  INDEX (item_id, created_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS orders (
  id INT AUTO_INCREMENT PRIMARY KEY,
  customer_id INT NULL,
  customer_name VARCHAR(150),
  channel ENUM('online','walk-in','pos') NOT NULL,
  status ENUM('pending','ready','completed','cancelled') NOT NULL DEFAULT 'pending',
  gcash_reference VARCHAR(80) NULL,
  payment_method VARCHAR(20) NOT NULL DEFAULT 'cash',
  payment_status ENUM('unpaid','paid') NOT NULL DEFAULT 'unpaid',
  total DECIMAL(12,2) NOT NULL DEFAULT 0,
  note VARCHAR(300),
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  completed_at DATETIME NULL,
  FOREIGN KEY (customer_id) REFERENCES users(id),
  INDEX (status), INDEX (completed_at)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS order_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  item_id INT NOT NULL,
  qty DECIMAL(12,3) NOT NULL,
  price DECIMAL(10,2) NOT NULL,
  FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
  FOREIGN KEY (item_id) REFERENCES items(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS purchases (
  id INT AUTO_INCREMENT PRIMARY KEY,
  supplier_id INT NOT NULL,
  status ENUM('ordered','delivered','received','cancelled') NOT NULL DEFAULT 'ordered',
  total DECIMAL(12,2) NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  delivered_at DATETIME NULL,
  received_at DATETIME NULL,
  FOREIGN KEY (supplier_id) REFERENCES suppliers(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS purchase_items (
  id INT AUTO_INCREMENT PRIMARY KEY,
  purchase_id INT NOT NULL,
  item_id INT NOT NULL,
  qty DECIMAL(12,3) NOT NULL,
  unit_cost DECIMAL(10,2) NOT NULL,
  FOREIGN KEY (purchase_id) REFERENCES purchases(id) ON DELETE CASCADE,
  FOREIGN KEY (item_id) REFERENCES items(id)
) ENGINE=InnoDB;

-- Convenience views for reports
CREATE OR REPLACE VIEW v_low_stock AS
  SELECT id, name, category, unit, stock, reorder_level FROM items WHERE active=1 AND stock <= reorder_level;

CREATE OR REPLACE VIEW v_sales_by_item AS
  SELECT DATE(o.completed_at) AS sale_date, i.id AS item_id, i.name,
         SUM(oi.qty) AS qty_sold, SUM(oi.qty*oi.price) AS revenue, SUM(oi.qty*(oi.price-i.cost)) AS gross_profit
  FROM order_items oi JOIN orders o ON o.id=oi.order_id JOIN items i ON i.id=oi.item_id
  WHERE o.status='completed' GROUP BY DATE(o.completed_at), i.id, i.name;

-- Sample data is inserted only when it is not already present.
INSERT INTO suppliers(name,contact,phone,address)
SELECT 'Bukidnon Cacao Growers Coop','Maria Santos','0917-000-0001','Valencia City, Bukidnon'
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM suppliers WHERE name='Bukidnon Cacao Growers Coop');
INSERT INTO suppliers(name,contact,phone,address)
SELECT 'Malaybalay Packaging Supply','Jose Reyes','0917-000-0002','Malaybalay City, Bukidnon'
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM suppliers WHERE name='Malaybalay Packaging Supply');

INSERT IGNORE INTO users(username,password_hash,full_name,role,supplier_id) VALUES
 ('admin','scrypt:32768:8:1$aPCPmbx5gogLwEoP$83a3bb6bba2ace4c4e2006c993c899dc7b14b71e7b2eeeb7bc3bfbe8d5f1499cbbf61063d4344c2f67db9cc9893cd7f9308f10b2c01c52703b74a85e8a741729','System Administrator','admin',NULL),
 ('staff','scrypt:32768:8:1$9l3n1iZMnKAWPqLQ$06cfe259de795789db2caa95da3be74b73761b2c5b25e5a2b04452f2ee3af9e892c620ff861d86d21743cd46923c9ed6917b9ecdbdcfe40dc7ec23bde205e6c3','Store Staff','staff',NULL),
 ('customer','scrypt:32768:8:1$88Aa9Lpi7RBQRYGx$400460760d97b625f7453e2660649abfd4de38bda4534f590416a73d57e2086f69b79c33d5f40078ffd74507b8748c3fb4fe69672ef07fb9c8c5e89f613b18fd','Sample Customer','customer',NULL);
INSERT IGNORE INTO users(username,password_hash,full_name,role,supplier_id)
SELECT 'supplier1','scrypt:32768:8:1$m6NCQi57Y06H05IU$e82cc895fd77b0be39c15913075511a58714dda850fd310ab797aebcd150675fd1fa6cb9c32f36f0a3b2a015d5070896570f8f1743f24a53364d499a04828751',name,'supplier',id
FROM suppliers WHERE name='Bukidnon Cacao Growers Coop' LIMIT 1;
INSERT IGNORE INTO users(username,password_hash,full_name,role,supplier_id)
SELECT 'supplier2','scrypt:32768:8:1$m6NCQi57Y06H05IU$e82cc895fd77b0be39c15913075511a58714dda850fd310ab797aebcd150675fd1fa6cb9c32f36f0a3b2a015d5070896570f8f1743f24a53364d499a04828751',name,'supplier',id
FROM suppliers WHERE name='Malaybalay Packaging Supply' LIMIT 1;

INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Dried Cacao Beans','raw','kg',0,180,120,40 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Dried Cacao Beans' AND category='raw');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Sugar','raw','kg',0,65,30,20 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Sugar' AND category='raw');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Packaging Pouches','raw','pc',0,3,300,100 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Packaging Pouches' AND category='raw');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Tablea (10 pcs pack)','finished','pack',150,90,40,15 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Tablea (10 pcs pack)' AND category='finished');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Cacao Nibs 250g','finished','pack',220,140,25,10 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Cacao Nibs 250g' AND category='finished');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Cacao Powder 250g','finished','pack',260,160,18,10 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Cacao Powder 250g' AND category='finished');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Dark Chocolate Bar 70%','finished','bar',120,70,8,12 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Dark Chocolate Bar 70%' AND category='finished');
INSERT INTO items(name,category,unit,price,cost,stock,reorder_level)
SELECT 'Cacao Butter 100g','finished','pc',300,190,14,5 FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM items WHERE name='Cacao Butter 100g' AND category='finished');

INSERT INTO stock_movements(item_id,change_qty,reason)
SELECT i.id,i.stock,'opening balance' FROM items i
WHERE i.name IN ('Dried Cacao Beans','Sugar','Packaging Pouches','Tablea (10 pcs pack)','Cacao Nibs 250g','Cacao Powder 250g','Dark Chocolate Bar 70%','Cacao Butter 100g')
  AND NOT EXISTS (
    SELECT 1 FROM stock_movements sm WHERE sm.item_id=i.id AND sm.reason='opening balance'
  );
