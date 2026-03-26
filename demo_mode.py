"""
demo_mode.py — Local SQL Generator (No API Key Required)
=========================================================
When both Gemini and OpenAI quotas are exhausted, Demo Mode kicks in.
It uses pattern-matching to convert common natural language queries into
SQL — no API call, no quota, no rate limits.

This is also useful for:
  • Demos and presentations
  • Interview projects (show the app working end-to-end)
  • Testing the database layer independently

How it works:
  1. Tokenize the user question into keywords
  2. Match against known patterns (top-N, date filter, aggregation, etc.)
  3. Map to the correct table + columns from the live schema
  4. Return a valid SQL string

Supported query types:
  • Top-N customers / products / orders by a metric
  • Date filters: "last month", "this month", "this year"
  • Aggregations: total, average, count, sum
  • Filters: by region, by status, by category
  • Simple list queries: "show all ...", "list all ..."
"""

import re
from utils import setup_logger

logger = setup_logger("demo_mode")


# ─── Keyword Maps ─────────────────────────────────────────────────────────────

# Maps user words → SQL table names
TABLE_KEYWORDS: dict[str, str] = {
    "customer":   "customers",
    "customers":  "customers",
    "client":     "customers",
    "buyer":      "customers",
    "order":      "orders",
    "orders":     "orders",
    "purchase":   "orders",
    "sale":       "orders",
    "sales":      "orders",
    "product":    "products",
    "products":   "products",
    "item":       "products",
    "items":      "order_items",
    "orderitem":  "order_items",
}

# Maps user words → SQL column references
METRIC_KEYWORDS: dict[str, str] = {
    "revenue":     "revenue",
    "sales":       "total_amount",
    "amount":      "total_amount",
    "spend":       "total_amount",
    "spending":    "total_amount",
    "price":       "price",
    "value":       "total_amount",
    "quantity":    "quantity",
    "stock":       "stock",
}

# Maps user words → ORDER BY direction
ORDER_KEYWORDS: dict[str, str] = {
    "top":      "DESC",
    "highest":  "DESC",
    "most":     "DESC",
    "best":     "DESC",
    "largest":  "DESC",
    "biggest":  "DESC",
    "lowest":   "ASC",
    "least":    "ASC",
    "smallest": "ASC",
    "worst":    "ASC",
    "bottom":   "ASC",
}

STATUS_KEYWORDS: list[str] = [
    "pending", "processing", "shipped", "delivered", "cancelled"
]

REGION_KEYWORDS: list[str] = ["north", "south", "east", "west"]


# ─── Main Generator ───────────────────────────────────────────────────────────

def generate_sql_locally(user_query: str, schema: str) -> tuple[str, str]:
    """
    Generate SQL from a natural language question without calling any LLM API.

    Args:
        user_query: The user's natural language question.
        schema:     Schema string (used for validation — not heavily parsed).

    Returns:
        (sql, explanation_text)

    The SQL will be a valid read-only SELECT query targeting the sample database.
    Falls back to a safe default query if no pattern matches.
    """
    q = user_query.lower().strip()
    tokens = set(re.findall(r"\w+", q))
    logger.info("[Demo Mode] Generating SQL locally for: '%s'", user_query[:80])

    sql = _match_pattern(q, tokens)
    explanation = _build_explanation(user_query, sql)

    logger.info("[Demo Mode] Generated SQL: %s", sql[:120])
    return sql, explanation


def _match_pattern(q: str, tokens: set) -> str:
    """
    Try each pattern in order; return the first match.
    Patterns are ordered from most-specific to most-general.
    """

    # ── Pattern: Top N <table> by <metric> ──────────────────────────────────
    top_match = re.search(
        r"(?:top|best|highest|most)\s+(\d+)\s+(\w+)", q
    )
    if top_match:
        limit = int(top_match.group(1))
        subject = top_match.group(2)
        return _top_n_query(subject, limit, q, tokens)

    # ── Pattern: "top customers", "best products" (no N) ────────────────────
    if re.search(r"(?:top|best|highest|most)\s+(\w+)", q):
        m = re.search(r"(?:top|best|highest|most)\s+(\w+)", q)
        target = m.group(1)
        return _top_n_query(target, 5, q, tokens)

    # ── Pattern: last month / this month / this year ─────────────────────────
    if "last month" in q:
        return _date_filter_query("last_month")
    if "this month" in q:
        return _date_filter_query("this_month")
    if "this year" in q or "current year" in q:
        return _date_filter_query("this_year")

    # ── Pattern: monthly trend / monthly revenue ─────────────────────────────
    if any(w in tokens for w in ["monthly", "month", "trend"]):
        return (
            "SELECT YEAR(order_date) AS year, MONTH(order_date) AS month, "
            "COUNT(*) AS order_count, SUM(total_amount) AS monthly_revenue "
            "FROM orders "
            "GROUP BY YEAR(order_date), MONTH(order_date) "
            "ORDER BY year, month"
        )

    # ── Pattern: total sales per region ─────────────────────────────────────
    if "region" in tokens and any(w in tokens for w in ["total", "sales", "revenue"]):
        return (
            "SELECT c.region, COUNT(o.id) AS total_orders, "
            "SUM(o.total_amount) AS total_revenue "
            "FROM customers c "
            "JOIN orders o ON c.id = o.customer_id "
            "GROUP BY c.region "
            "ORDER BY total_revenue DESC"
        )

    # ── Pattern: average order value ─────────────────────────────────────────
    if any(w in tokens for w in ["average", "avg", "mean"]):
        if any(w in tokens for w in ["order", "orders"]):
            return (
                "SELECT c.name, COUNT(o.id) AS order_count, "
                "AVG(o.total_amount) AS avg_order_value, "
                "SUM(o.total_amount) AS total_spent "
                "FROM customers c "
                "JOIN orders o ON c.id = o.customer_id "
                "GROUP BY c.id, c.name "
                "ORDER BY avg_order_value DESC"
            )
        if any(w in tokens for w in ["product", "products", "price"]):
            return "SELECT category, AVG(price) AS avg_price FROM products GROUP BY category ORDER BY avg_price DESC"

    # ── Pattern: count orders by status ─────────────────────────────────────
    if "status" in tokens:
        return (
            "SELECT status, COUNT(*) AS count, SUM(total_amount) AS total_value "
            "FROM orders GROUP BY status ORDER BY count DESC"
        )

    # ── Pattern: products never ordered ─────────────────────────────────────
    if ("never" in tokens or "not" in tokens) and "order" in " ".join(tokens):
        return (
            "SELECT p.id, p.name, p.category, p.price "
            "FROM products p "
            "WHERE p.id NOT IN (SELECT DISTINCT product_id FROM order_items) "
            "ORDER BY p.name"
        )

    # ── Pattern: customers with N+ orders ───────────────────────────────────
    n_orders_match = re.search(r"more than\s+(\d+)\s+orders?|(\d+)\+\s*orders?", q)
    if n_orders_match and any(w in tokens for w in ["customer", "customers"]):
        n = int(n_orders_match.group(1) or n_orders_match.group(2))
        return (
            f"SELECT c.name, c.email, c.region, COUNT(o.id) AS order_count "
            f"FROM customers c "
            f"JOIN orders o ON c.id = o.customer_id "
            f"GROUP BY c.id, c.name, c.email, c.region "
            f"HAVING order_count > {n} "
            f"ORDER BY order_count DESC"
        )

    # ── Pattern: orders by specific status ──────────────────────────────────
    for status in STATUS_KEYWORDS:
        if status in q:
            return (
                f"SELECT o.id, c.name AS customer, o.order_date, o.total_amount, o.status "
                f"FROM orders o JOIN customers c ON o.customer_id = c.id "
                f"WHERE o.status = '{status}' "
                f"ORDER BY o.order_date DESC"
            )

    # ── Pattern: customers by region ─────────────────────────────────────────
    for region in REGION_KEYWORDS:
        if region in q:
            return (
                f"SELECT name, email, revenue FROM customers "
                f"WHERE LOWER(region) = '{region}' "
                f"ORDER BY revenue DESC"
            )

    # ── Pattern: show/list all <table> ──────────────────────────────────────
    for kw, table in TABLE_KEYWORDS.items():
        if kw in tokens:
            if table == "customers":
                return "SELECT id, name, email, region, joined_date, revenue FROM customers ORDER BY revenue DESC LIMIT 20"
            elif table == "orders":
                return (
                    "SELECT o.id, c.name AS customer, o.order_date, o.total_amount, o.status "
                    "FROM orders o JOIN customers c ON o.customer_id = c.id "
                    "ORDER BY o.order_date DESC LIMIT 20"
                )
            elif table == "products":
                return "SELECT id, name, category, price, stock FROM products ORDER BY price DESC LIMIT 20"
            elif table == "order_items":
                return (
                    "SELECT oi.id, p.name AS product, oi.quantity, oi.unit_price, oi.subtotal "
                    "FROM order_items oi JOIN products p ON oi.product_id = p.id LIMIT 20"
                )

    # ── Default fallback ─────────────────────────────────────────────────────
    return (
        "SELECT c.name, c.region, c.revenue, "
        "COUNT(o.id) AS total_orders, SUM(o.total_amount) AS total_spent "
        "FROM customers c LEFT JOIN orders o ON c.id = o.customer_id "
        "GROUP BY c.id, c.name, c.region, c.revenue "
        "ORDER BY c.revenue DESC LIMIT 10"
    )


def _top_n_query(subject: str, limit: int, q: str, tokens: set) -> str:
    """Generate a TOP-N query for the closest matching table + metric."""

    # Determine metric (what to sort by)
    order_col = "revenue"   # default
    for kw, col in METRIC_KEYWORDS.items():
        if kw in tokens:
            order_col = col
            break

    # Determine table from subject word
    if subject in ("customer", "customers", "client", "buyer"):
        return (
            f"SELECT name, email, region, revenue "
            f"FROM customers "
            f"ORDER BY revenue DESC "
            f"LIMIT {limit}"
        )

    if subject in ("product", "products", "item"):
        # Best-selling products by units sold
        return (
            f"SELECT p.name, p.category, p.price, "
            f"SUM(oi.quantity) AS units_sold, "
            f"SUM(oi.subtotal) AS total_revenue "
            f"FROM products p "
            f"JOIN order_items oi ON p.id = oi.product_id "
            f"GROUP BY p.id, p.name, p.category, p.price "
            f"ORDER BY units_sold DESC "
            f"LIMIT {limit}"
        )

    if subject in ("order", "orders", "sale", "sales"):
        return (
            f"SELECT o.id, c.name AS customer, o.order_date, "
            f"o.total_amount, o.status "
            f"FROM orders o "
            f"JOIN customers c ON o.customer_id = c.id "
            f"ORDER BY o.total_amount DESC "
            f"LIMIT {limit}"
        )

    # Default: customers by revenue
    return (
        f"SELECT name, email, region, revenue "
        f"FROM customers "
        f"ORDER BY revenue DESC "
        f"LIMIT {limit}"
    )


def _date_filter_query(period: str) -> str:
    """Generate an orders query filtered by a date period."""
    if period == "last_month":
        date_condition = (
            "YEAR(order_date) = YEAR(DATE_SUB(CURDATE(), INTERVAL 1 MONTH)) "
            "AND MONTH(order_date) = MONTH(DATE_SUB(CURDATE(), INTERVAL 1 MONTH))"
        )
    elif period == "this_month":
        date_condition = (
            "YEAR(order_date) = YEAR(CURDATE()) "
            "AND MONTH(order_date) = MONTH(CURDATE())"
        )
    else:  # this_year
        date_condition = "YEAR(order_date) = YEAR(CURDATE())"

    return (
        f"SELECT o.id, c.name AS customer, o.order_date, "
        f"o.total_amount, o.status "
        f"FROM orders o "
        f"JOIN customers c ON o.customer_id = c.id "
        f"WHERE {date_condition} "
        f"ORDER BY o.order_date DESC"
    )


def _build_explanation(user_query: str, sql: str) -> str:
    """
    Build a simple local explanation string — no API call needed.
    Tailored to common query types using keyword detection.
    """
    q = user_query.lower()

    if "top" in q or "best" in q or "highest" in q:
        m = re.search(r"(\d+)", q)
        n = m.group(1) if m else "5"
        return (
            f"Here are the top {n} results ranked by the most relevant metric. "
            f"The data is sorted in descending order so the highest values appear first. "
            f"(Generated in Demo Mode — no API key needed)"
        )
    if "last month" in q:
        return (
            "This shows all orders placed during the previous calendar month. "
            "Results are sorted by date, newest first. "
            "(Generated in Demo Mode — no API key needed)"
        )
    if "region" in q:
        return (
            "This groups the data by geographic region and calculates totals for each. "
            "You can see which regions have the highest activity. "
            "(Generated in Demo Mode — no API key needed)"
        )
    if "average" in q or "avg" in q:
        return (
            "This calculates average values across the dataset. "
            "Higher averages indicate stronger performance. "
            "(Generated in Demo Mode — no API key needed)"
        )
    if "never" in q or "not ordered" in q:
        return (
            "These products have never appeared in any order. "
            "They may need attention — consider promotions or removing from catalog. "
            "(Generated in Demo Mode — no API key needed)"
        )

    return (
        f"Here are the results for your query. "
        f"Data is pulled directly from your MySQL database. "
        f"(Generated in Demo Mode — no API key needed)"
    )
