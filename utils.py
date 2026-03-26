"""
utils.py — Helper functions for the NL2SQL Query Engine
=========================================================
Provides logging setup, query sanitization/safety checks,
result formatting utilities, caching helpers, and
schema truncation for token optimization.
"""

import logging
import re
import os
import time
from datetime import datetime
from functools import lru_cache
from typing import Any

# ─── Throttling State ─────────────────────────────────────────────────────────
# Track the timestamp of the last API call to enforce minimum spacing
_last_api_call_time: float = 0.0
MIN_REQUEST_INTERVAL: float = float(os.getenv("MIN_REQUEST_INTERVAL", "3.0"))  # seconds

# ─── Logging Setup ───────────────────────────────────────────────────────────

def setup_logger(name: str = "nl2sql", level: int = logging.INFO) -> logging.Logger:
    """
    Create and return a module-level logger with both file and console handlers.
    All log files are stored in logs/ directory.
    """
    os.makedirs("logs", exist_ok=True)
    log_filename = f"logs/{name}_{datetime.now().strftime('%Y%m%d')}.log"

    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Avoid duplicate handlers when Streamlit hot-reloads
    if not logger.handlers:
        # Console handler — coloured output in terminal
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.DEBUG)
        console_format = logging.Formatter(
            "[%(asctime)s] %(levelname)-8s %(name)s » %(message)s",
            datefmt="%H:%M:%S",
        )
        console_handler.setFormatter(console_format)

        # File handler — persistent log file
        file_handler = logging.FileHandler(log_filename, encoding="utf-8")
        file_handler.setLevel(logging.INFO)
        file_format = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
        )
        file_handler.setFormatter(file_format)

        logger.addHandler(console_handler)
        logger.addHandler(file_handler)

    return logger


# Module-level logger used by helper functions below
logger = setup_logger("utils")

# ─── SQL Safety Checker ──────────────────────────────────────────────────────

# Keywords that are dangerous to execute (DML/DDL destructive ops)
BLOCKED_KEYWORDS: list[str] = [
    r"\bDROP\b",
    r"\bDELETE\b",
    r"\bTRUNCATE\b",
    r"\bALTER\b",
    r"\bINSERT\b",
    r"\bUPDATE\b",
    r"\bREPLACE\b",
    r"\bCREATE\b",
    r"\bGRANT\b",
    r"\bREVOKE\b",
    r"\bSHUTDOWN\b",
    r"\bEXEC\b",
    r"\bEXECUTE\b",
    r"\bxp_\w+",          # MS-SQL extended procedures
    r"--",                 # inline SQL comment (injection attempt)
    r"/\*.*?\*/",          # block comment injection
]


def is_query_safe(sql: str) -> tuple[bool, str]:
    """
    Check whether a SQL string is safe to execute.

    Returns:
        (True, "")               – query is safe
        (False, reason_message)  – query is blocked
    """
    sql_upper = sql.upper()
    for pattern in BLOCKED_KEYWORDS:
        if re.search(pattern, sql_upper, re.IGNORECASE | re.DOTALL):
            reason = f"Blocked keyword/pattern detected: `{pattern.strip(r'\\b')}`"
            logger.warning("Safety check failed — %s | query: %s", reason, sql[:120])
            return False, reason

    logger.debug("Safety check passed for query: %s", sql[:120])
    return True, ""


def clean_sql(sql: str) -> str:
    """
    Strip markdown code fences and whitespace that Gemini sometimes adds
    around the SQL output.

    Example input:  ```sql\\nSELECT * FROM orders\\n```
    Example output: SELECT * FROM orders
    """
    # Remove triple backtick fences with optional language tag
    sql = re.sub(r"```(?:sql)?", "", sql, flags=re.IGNORECASE)
    sql = sql.replace("`", "").strip()
    # Collapse multiple blank lines
    sql = re.sub(r"\n{3,}", "\n\n", sql)
    return sql


# ─── Result Formatting ───────────────────────────────────────────────────────

def format_number(value: Any) -> Any:
    """
    Format numeric values with thousand separators for display.
    Non-numeric values are returned unchanged.
    """
    if isinstance(value, (int, float)):
        return f"{value:,}"
    return value


def truncate_text(text: str, max_length: int = 80) -> str:
    """Truncate long strings for display, appending '…'."""
    if len(text) > max_length:
        return text[: max_length - 1] + "…"
    return text


# ─── Query History ───────────────────────────────────────────────────────────

class QueryHistory:
    """
    Lightweight in-memory query history store for the Streamlit session.
    Each entry contains timestamp, natural language question, generated SQL,
    row count, and success flag.
    """

    def __init__(self, max_entries: int = 50) -> None:
        self._history: list[dict] = []
        self._max = max_entries

    def add(
        self,
        question: str,
        sql: str,
        row_count: int = 0,
        success: bool = True,
        error: str = "",
    ) -> None:
        entry = {
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "question": question,
            "sql": sql,
            "row_count": row_count,
            "success": success,
            "error": error,
        }
        self._history.insert(0, entry)  # newest first
        if len(self._history) > self._max:
            self._history.pop()

    def get_all(self) -> list[dict]:
        return self._history

    def clear(self) -> None:
        self._history.clear()

    def __len__(self) -> int:
        return len(self._history)


# ─── Misc Helpers ────────────────────────────────────────────────────────────

@lru_cache(maxsize=128)
def cached_schema_hash(schema_str: str) -> int:
    """
    Return a hash of the schema string — useful for detecting schema changes
    and invalidating caches without re-querying the DB every time.
    """
    return hash(schema_str)


def bullet_list(items: list[str]) -> str:
    """Format a Python list as a markdown bullet list string."""
    return "\n".join(f"• {item}" for item in items)


# ─── Token Optimization ───────────────────────────────────────────────────────

def truncate_schema(schema: str, user_query: str, max_chars: int = 1500) -> str:
    """
    Return a compact schema string that fits within max_chars.

    Strategy:
      1. If full schema fits, return as-is.
      2. Try keeping only tables whose names appear in the user query.
      3. If still too long, hard-truncate with a note.

    Dramatically reduces token usage on the free tier.

    Args:
        schema:     Full schema string from db_connector.get_schema_string().
        user_query: User's question (used for relevance matching).
        max_chars:  Character budget for the schema section.

    Returns:
        A schema string <= max_chars characters.
    """
    logger_local = setup_logger("utils")

    if len(schema) <= max_chars:
        return schema  # Already fits

    # Strategy 1: Keep only tables mentioned in the query
    query_lower = user_query.lower()
    table_blocks: list[str] = []
    current_block: list[str] = []

    for line in schema.splitlines():
        if line.strip().startswith("Table:"):
            if current_block:
                table_blocks.append("\n".join(current_block))
            current_block = [line]
        else:
            current_block.append(line)

    if current_block:
        table_blocks.append("\n".join(current_block))

    relevant_blocks: list[str] = []
    for block in table_blocks:
        first_line = block.strip().splitlines()[0] if block.strip() else ""
        table_name = first_line.replace("Table:", "").strip().lower()
        if table_name and table_name in query_lower:
            relevant_blocks.append(block)

    if relevant_blocks:
        candidate = "\n\n".join(relevant_blocks)
        if len(candidate) <= max_chars:
            logger_local.debug(
                "Schema: kept %d/%d tables (%d -> %d chars).",
                len(relevant_blocks), len(table_blocks), len(schema), len(candidate),
            )
            return candidate

    # Strategy 2: Hard truncate
    truncated = schema[:max_chars - 50]
    last_newline = truncated.rfind("\n")
    if last_newline > max_chars // 2:
        truncated = truncated[:last_newline]
    truncated += "\n... [schema truncated to save tokens]"
    logger_local.debug("Schema hard-truncated: %d -> %d chars.", len(schema), len(truncated))
    return truncated


# ─── Request Throttling ───────────────────────────────────────────────────────

def enforce_throttle() -> None:
    """
    Enforce a minimum gap between API requests to respect rate limits.

    Sleeps for the remaining interval if the last API call was too recent.
    Controlled by MIN_REQUEST_INTERVAL env var (default 3.0 seconds).
    Set MIN_REQUEST_INTERVAL=0 in .env to disable.
    """
    global _last_api_call_time
    now = time.time()
    elapsed = now - _last_api_call_time
    gap = MIN_REQUEST_INTERVAL - elapsed

    if gap > 0:
        logger.debug("Throttling: sleeping %.1fs.", gap)
        time.sleep(gap)

    _last_api_call_time = time.time()
