"""
db_connector.py — MySQL Connection & Schema Extraction
=======================================================
Handles all database interactions:
  • Establishing a SQLAlchemy connection pool
  • Fetching table schema (columns + types) as a structured string
  • Exposing a raw execute helper used by query_executor.py
"""

import os
from typing import Any

import mysql.connector
import sqlalchemy
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from dotenv import load_dotenv

from utils import setup_logger

# Load environment variables from .env file
load_dotenv()

logger = setup_logger("db_connector")


# ─── Configuration ────────────────────────────────────────────────────────────

class DBConfig:
    """Reads DB credentials from environment variables."""

    HOST: str = os.getenv("DB_HOST", "localhost")
    PORT: int = int(os.getenv("DB_PORT", 3306))
    USER: str = os.getenv("DB_USER", "root")
    PASSWORD: str = os.getenv("DB_PASSWORD", "")
    DATABASE: str = os.getenv("DB_NAME", "nl2sql_db")

    @classmethod
    def connection_url(cls) -> str:
        """Build a SQLAlchemy-compatible MySQL connection URL."""
        return (
            f"mysql+mysqlconnector://{cls.USER}:{cls.PASSWORD}"
            f"@{cls.HOST}:{cls.PORT}/{cls.DATABASE}"
        )


# ─── Database Connector ───────────────────────────────────────────────────────

class DatabaseConnector:
    """
    Wraps a SQLAlchemy engine — provides schema introspection and
    query execution in one place.

    Usage:
        db = DatabaseConnector()
        schema = db.get_schema_string()
        rows, cols = db.execute_query("SELECT * FROM customers LIMIT 5")
    """

    def __init__(self) -> None:
        self._engine: sqlalchemy.engine.Engine | None = None
        self._connect()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _connect(self) -> None:
        """
        Create the SQLAlchemy engine.  Raises a RuntimeError with a human-
        friendly message if the connection fails (wrong password, DB missing, etc.)
        """
        try:
            url = DBConfig.connection_url()
            # pool_pre_ping ensures stale connections are recycled automatically
            self._engine = create_engine(url, pool_pre_ping=True, echo=False)
            # Eagerly test the connection
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info(
                "✅ Connected to MySQL — %s@%s:%s/%s",
                DBConfig.USER, DBConfig.HOST, DBConfig.PORT, DBConfig.DATABASE,
            )
        except OperationalError as e:
            msg = (
                f"❌ Could not connect to MySQL.\n"
                f"   Host    : {DBConfig.HOST}:{DBConfig.PORT}\n"
                f"   Database: {DBConfig.DATABASE}\n"
                f"   User    : {DBConfig.USER}\n"
                f"   Error   : {e.orig}"
            )
            logger.error(msg)
            raise RuntimeError(msg) from e

    # ── Public API ────────────────────────────────────────────────────────────

    def is_connected(self) -> bool:
        """Return True if the engine can reach the database."""
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def get_schema(self) -> dict[str, list[dict]]:
        """
        Introspect all tables and their columns.

        Returns:
            {
              "customers": [
                  {"name": "id",    "type": "INT",     "nullable": False},
                  {"name": "email", "type": "VARCHAR",  "nullable": True},
                  ...
              ],
              ...
            }
        """
        try:
            inspector = inspect(self._engine)
            schema: dict[str, list[dict]] = {}

            for table_name in inspector.get_table_names():
                columns = []
                for col in inspector.get_columns(table_name):
                    columns.append(
                        {
                            "name": col["name"],
                            "type": str(col["type"]),
                            "nullable": col.get("nullable", True),
                        }
                    )
                schema[table_name] = columns

            logger.debug("Schema fetched — %d table(s) found.", len(schema))
            return schema
        except SQLAlchemyError as e:
            logger.error("Schema fetch failed: %s", e)
            raise

    def get_schema_string(self) -> str:
        """
        Return the schema as a human-readable string suitable for injecting
        into the Gemini prompt.

        Example output:
            Table: customers
              - id          INT           NOT NULL
              - name        VARCHAR(100)  NULL
              - revenue     DECIMAL(10,2) NOT NULL
        """
        schema = self.get_schema()
        lines: list[str] = []

        for table, columns in schema.items():
            lines.append(f"Table: {table}")
            for col in columns:
                nullable = "NULL" if col["nullable"] else "NOT NULL"
                lines.append(f"  - {col['name']:<20} {col['type']:<20} {nullable}")
            lines.append("")  # blank line between tables

        return "\n".join(lines).strip()

    def execute_query(self, sql: str) -> tuple[list[dict], list[str]]:
        """
        Execute a SELECT query and return results.

        Args:
            sql: A SQL string (should be read-only / SELECT).

        Returns:
            (rows, column_names)
            rows          – list of dicts  {col_name: value, ...}
            column_names  – ordered list of column names

        Raises:
            ValueError   – if the query is empty
            RuntimeError – wraps any DB-level exception with a clean message
        """
        if not sql or not sql.strip():
            raise ValueError("SQL query is empty.")

        try:
            logger.info("Executing SQL: %s", sql[:200])
            with self._engine.connect() as conn:
                result = conn.execute(text(sql))
                column_names = list(result.keys())
                rows = [dict(zip(column_names, row)) for row in result.fetchall()]

            logger.info("Query returned %d row(s).", len(rows))
            return rows, column_names

        except SQLAlchemyError as e:
            # Extract the original MySQL error message for cleaner display
            original = getattr(e.orig, "msg", str(e))
            logger.error("SQL execution error: %s", original)
            raise RuntimeError(f"Database error: {original}") from e

    def get_sample_rows(self, table: str, limit: int = 3) -> list[dict]:
        """
        Fetch a few sample rows from a table — useful for debugging.
        """
        rows, _ = self.execute_query(f"SELECT * FROM `{table}` LIMIT {limit}")
        return rows
