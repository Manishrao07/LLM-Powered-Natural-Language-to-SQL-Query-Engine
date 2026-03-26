"""
setup_db.py — Create Sample MySQL Database & Data
===================================================
Run this ONCE to bootstrap your MySQL database with
realistic sample data for testing the NL2SQL engine.

Usage:
    python setup_db.py

Tables created:
    • customers    — customer profiles with region
    • products     — product catalog with categories
    • orders       — order headers (customer + date)
    • order_items  — line items (product + quantity + price)
"""

import os
import sys
import mysql.connector
from mysql.connector import errorcode
from dotenv import load_dotenv

load_dotenv()

# ─── Config ──────────────────────────────────────────────────────────────────

DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", 3306)),
    "user":     os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
}
DB_NAME = os.getenv("DB_NAME", "nl2sql_db")

# ─── DDL & DML ────────────────────────────────────────────────────────────────

DDL_STATEMENTS = [
    f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci",
    f"USE `{DB_NAME}`",

    # Customers
    """
    CREATE TABLE IF NOT EXISTS customers (
        id          INT AUTO_INCREMENT PRIMARY KEY,
        name        VARCHAR(100) NOT NULL,
        email       VARCHAR(150) UNIQUE NOT NULL,
        region      VARCHAR(50)  NOT NULL,
        joined_date DATE         NOT NULL,
        revenue     DECIMAL(12,2) DEFAULT 0.00,
        INDEX idx_region (region)
    )
    """,

    # Products
    """
    CREATE TABLE IF NOT EXISTS products (
        id          INT AUTO_INCREMENT PRIMARY KEY,
        name        VARCHAR(150) NOT NULL,
        category    VARCHAR(80)  NOT NULL,
        price       DECIMAL(10,2) NOT NULL,
        stock       INT DEFAULT 0,
        INDEX idx_category (category)
    )
    """,

    # Orders
    """
    CREATE TABLE IF NOT EXISTS orders (
        id          INT AUTO_INCREMENT PRIMARY KEY,
        customer_id INT NOT NULL,
        order_date  DATE NOT NULL,
        status      ENUM('pending','processing','shipped','delivered','cancelled') DEFAULT 'pending',
        total_amount DECIMAL(12,2) DEFAULT 0.00,
        FOREIGN KEY (customer_id) REFERENCES customers(id),
        INDEX idx_order_date (order_date),
        INDEX idx_customer (customer_id)
    )
    """,

    # Order Items
    """
    CREATE TABLE IF NOT EXISTS order_items (
        id          INT AUTO_INCREMENT PRIMARY KEY,
        order_id    INT NOT NULL,
        product_id  INT NOT NULL,
        quantity    INT NOT NULL DEFAULT 1,
        unit_price  DECIMAL(10,2) NOT NULL,
        subtotal    DECIMAL(12,2) GENERATED ALWAYS AS (quantity * unit_price) STORED,
        FOREIGN KEY (order_id)   REFERENCES orders(id),
        FOREIGN KEY (product_id) REFERENCES products(id),
        INDEX idx_order (order_id),
        INDEX idx_product (product_id)
    )
    """,
]

SAMPLE_CUSTOMERS = """
INSERT INTO customers (name, email, region, joined_date, revenue) VALUES
('Alice Johnson',   'alice@example.com',   'North',  '2022-01-15', 45200.00),
('Bob Martinez',    'bob@example.com',     'South',  '2021-06-20', 32100.00),
('Carol White',     'carol@example.com',   'East',   '2023-03-10', 67800.00),
('David Lee',       'david@example.com',   'West',   '2022-09-05', 28900.00),
('Eva Brown',       'eva@example.com',     'North',  '2021-11-22', 89400.00),
('Frank Garcia',    'frank@example.com',   'South',  '2023-07-14', 15600.00),
('Grace Kim',       'grace@example.com',   'East',   '2022-04-30', 54300.00),
('Henry Wilson',    'henry@example.com',   'West',   '2021-08-18', 73200.00),
('Isabella Chen',   'isabella@example.com','North',  '2023-01-09', 38700.00),
('James Taylor',    'james@example.com',   'South',  '2022-12-01', 92100.00)
ON DUPLICATE KEY UPDATE revenue = VALUES(revenue)
"""

SAMPLE_PRODUCTS = """
INSERT INTO products (name, category, price, stock) VALUES
('Wireless Keyboard',    'Electronics',   79.99,  150),
('Ergonomic Mouse',      'Electronics',   49.99,  200),
('Standing Desk',        'Furniture',    399.00,   30),
('Monitor 27"',          'Electronics',  329.00,   75),
('Noise-Cancelling Headphones', 'Electronics', 249.99, 90),
('Office Chair',         'Furniture',    299.00,   45),
('Webcam HD',            'Electronics',   89.99,  120),
('Laptop Stand',         'Accessories',   39.99,  300),
('USB-C Hub',            'Accessories',   59.99,  180),
('Mechanical Keyboard',  'Electronics',  129.99,  100),
('Desk Lamp',            'Accessories',   34.99,  250),
('External SSD 1TB',     'Electronics',  109.99,   80)
ON DUPLICATE KEY UPDATE stock = VALUES(stock)
"""

SAMPLE_ORDERS = """
INSERT INTO orders (customer_id, order_date, status, total_amount) VALUES
(1,  '2025-01-05', 'delivered',  129.98),
(2,  '2025-01-12', 'delivered',  449.99),
(3,  '2025-01-20', 'shipped',    578.99),
(4,  '2025-02-01', 'delivered',   49.99),
(5,  '2025-02-10', 'delivered',  659.99),
(6,  '2025-02-14', 'cancelled',  129.99),
(7,  '2025-02-22', 'delivered',  429.97),
(8,  '2025-03-03', 'processing', 399.00),
(9,  '2025-03-11', 'delivered',  249.99),
(10, '2025-03-15', 'shipped',    219.98),
(1,  '2025-03-18', 'delivered',  329.00),
(3,  '2025-03-22', 'delivered',  169.98),
(5,  '2025-02-25', 'delivered',  299.00),
(2,  '2025-01-28', 'delivered',   59.99),
(7,  '2025-03-01', 'delivered',  389.98)
"""

SAMPLE_ORDER_ITEMS = """
INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES
(1,  1, 1,  79.99),
(1,  2, 1,  49.99),
(2,  3, 1, 399.00),
(2,  2, 1,  49.99),
(3,  4, 1, 329.00),
(3,  7, 1,  89.99),
(3,  8, 1,  39.99),
(3,  9, 1, 119.99),  -- adjusted
(4,  2, 1,  49.99),
(5,  5, 1, 249.99),
(5,  4, 1, 329.00),
(5,  9, 1,  59.99),
(6, 10, 1, 129.99),
(7,  6, 1, 299.00),
(7,  8, 2,  39.99),
(7, 11, 1,  34.99),
(8,  3, 1, 399.00),
(9,  5, 1, 249.99),
(10, 1, 1,  79.99),
(10, 9, 1,  59.99),
(10,11, 2,  34.99),
(11, 4, 1, 329.00),
(12, 1, 1,  79.99),
(12, 9, 1,  59.99),
(12,11, 1,  29.99),  -- adjusted
(13, 6, 1, 299.00),
(14, 9, 1,  59.99),
(15, 4, 1, 329.00),
(15,11, 2,  34.99)
"""


# ─── Runner ──────────────────────────────────────────────────────────────────

def setup():
    print("\n🛠️  Setting up MySQL database…\n")

    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor()
        print(f"✅ Connected to MySQL as '{DB_CONFIG['user']}@{DB_CONFIG['host']}'")

        # Run DDL
        for stmt in DDL_STATEMENTS:
            stmt = stmt.strip()
            if stmt:
                cursor.execute(stmt)
                conn.database = DB_NAME  # keep selected after CREATE DATABASE

        print(f"✅ Database `{DB_NAME}` and tables created.")

        # Insert sample data
        for label, sql in [
            ("customers",    SAMPLE_CUSTOMERS),
            ("products",     SAMPLE_PRODUCTS),
            ("orders",       SAMPLE_ORDERS),
            ("order_items",  SAMPLE_ORDER_ITEMS),
        ]:
            cursor.execute(sql)
            conn.commit()
            print(f"✅ Inserted sample {label}.")

        cursor.close()
        conn.close()

        print("\n🎉 Database setup complete!")
        print(f"   Database : {DB_NAME}")
        print(f"   Tables   : customers, products, orders, order_items")
        print("\n👉 Now run:  streamlit run ui.py\n")

    except mysql.connector.Error as err:
        if err.errno == errorcode.ER_ACCESS_DENIED_ERROR:
            print("❌ Access denied — check your DB_USER and DB_PASSWORD in .env")
        elif err.errno == errorcode.ER_BAD_DB_ERROR:
            print(f"❌ Database `{DB_NAME}` does not exist.")
        else:
            print(f"❌ MySQL error: {err}")
        sys.exit(1)


if __name__ == "__main__":
    setup()
