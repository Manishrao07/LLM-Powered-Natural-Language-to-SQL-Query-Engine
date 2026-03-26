"""
query_executor.py — Safe SQL Execution Engine (Quota-Aware)
=============================================================
Changes from original:
  • Imports and re-raises LLMRateLimitError / LLMQuotaExhaustedError
    so the UI can display specific, actionable messages.
  • Calls enforce_throttle() before each LLM call to space requests.
  • Separates "API quota error" from "DB execution error" in the result dict.
  • _error_result() now includes an error_type field used by the UI.
"""

import pandas as pd

from db_connector import DatabaseConnector
from query_generator import QueryGenerator
from llm_provider import LLMRateLimitError, LLMQuotaExhaustedError
from utils import setup_logger, is_query_safe, enforce_throttle

logger = setup_logger("query_executor")

# Max number of times to ask Gemini to fix a broken SQL query
MAX_SQL_FIX_ATTEMPTS = 2


class QueryExecutor:
    """
    End-to-end pipeline: natural_language → SQL → execute → result.

    Result dict schema:
        {
          "success":     bool,
          "sql":         str,
          "dataframe":   pd.DataFrame,
          "rows":        list[dict],
          "columns":     list[str],
          "explanation": str,
          "attempts":    int,
          "error":       str,
          "error_type":  str,  # "quota_exhausted" | "rate_limit" | "db_error" | ""
        }
    """

    def __init__(self, db: DatabaseConnector, generator: QueryGenerator) -> None:
        self._db = db
        self._gen = generator

    # ── Public API ────────────────────────────────────────────────────────────

    def run(self, user_query: str) -> dict:
        """
        Full pipeline: natural language → SQL → execute → plain-English result.

        Handles two very different error families:
          1. Gemini API errors (quota/rate-limit): returned with specific error_type
          2. MySQL execution errors: retried via Gemini SQL correction

        Args:
            user_query: Natural language question from the user.

        Returns:
            Standardised result dict (see class docstring).
        """
        # ── Step 1: Get schema ─────────────────────────────────────────────
        schema = self._db.get_schema_string()

        # ── Step 2: Generate SQL via Gemini (with throttling) ──────────────
        enforce_throttle()  # Ensure minimum spacing between requests
        try:
            sql = self._gen.generate_sql(schema, user_query)
        except LLMQuotaExhaustedError as e:
            logger.error("Quota exhausted during SQL generation: %s", e)
            return _error_result(
                sql="",
                error=str(e),
                attempts=1,
                error_type="quota_exhausted",
            )
        except LLMRateLimitError as e:
            logger.warning("Rate limit during SQL generation: %s", e)
            return _error_result(
                sql="",
                error=(
                    f"⏳ Gemini API rate limit hit. The API asked us to wait "
                    f"{e.retry_after_seconds:.0f} seconds. "
                    f"Please wait a moment and try again."
                ),
                attempts=1,
                error_type="rate_limit",
            )
        except Exception as e:
            logger.error("Unexpected error during SQL generation: %s", e)
            return _error_result(sql="", error=str(e), attempts=1, error_type="other")

        # ── Step 3: Execute SQL (with retry on DB errors) ──────────────────
        rows, columns, final_sql, db_error, attempts = self._execute_with_retry(
            schema=schema,
            user_query=user_query,
            sql=sql,
        )

        if db_error:
            return _error_result(
                sql=final_sql,
                error=db_error,
                attempts=attempts,
                error_type="db_error",
            )

        # ── Step 4: Generate explanation (quota-safe, has local fallback) ──
        enforce_throttle()
        explanation = ""
        try:
            explanation = self._gen.generate_explanation(user_query, final_sql, rows)
        except Exception as e:
            # Explanation is non-critical — log and continue with default text
            logger.warning("Explanation failed (non-fatal): %s", e)
            explanation = f"Query returned {len(rows)} result(s) successfully."

        # ── Step 5: Build and return success result ────────────────────────
        df = pd.DataFrame(rows, columns=columns) if rows else pd.DataFrame()

        logger.info(
            "Pipeline complete — rows=%d, attempts=%d", len(rows), attempts
        )

        return {
            "success":     True,
            "sql":         final_sql,
            "dataframe":   df,
            "rows":        rows,
            "columns":     columns,
            "explanation": explanation,
            "attempts":    attempts,
            "error":       "",
            "error_type":  "",
        }

    # ── Internal: DB-level Retry ──────────────────────────────────────────────

    def _execute_with_retry(
        self,
        schema: str,
        user_query: str,
        sql: str,
    ) -> tuple[list[dict], list[str], str, str, int]:
        """
        Try to execute sql, asking Gemini to fix it on failure.

        Only catches DB-level errors here. Gemini API errors during the
        fix step are propagated up (not worth retrying Gemini if quota is low).

        Returns:
            (rows, columns, final_sql, error_message, total_attempts)
        """
        current_sql = sql
        last_error = ""

        for attempt in range(1, MAX_SQL_FIX_ATTEMPTS + 2):
            logger.info("DB attempt %d/%d", attempt, MAX_SQL_FIX_ATTEMPTS + 1)

            # Safety gate — block dangerous queries
            safe, reason = is_query_safe(current_sql)
            if not safe:
                logger.error("Query blocked by safety check: %s", reason)
                return [], [], current_sql, f"🚫 Blocked: {reason}", attempt

            # Execute
            try:
                rows, columns = self._db.execute_query(current_sql)
                return rows, columns, current_sql, "", attempt

            except (RuntimeError, ValueError) as e:
                last_error = str(e)
                logger.warning("DB error on attempt %d: %s", attempt, last_error)

                if attempt <= MAX_SQL_FIX_ATTEMPTS:
                    logger.info("Asking Gemini to fix the SQL…")
                    enforce_throttle()
                    try:
                        current_sql = self._gen.retry_sql(
                            schema=schema,
                            user_query=user_query,
                            failed_sql=current_sql,
                            error_message=last_error,
                        )
                    except (LLMRateLimitError, LLMQuotaExhaustedError) as gem_err:
                        # Gemini can't help right now — return the DB error
                        logger.error("Gemini unavailable for SQL fix: %s", gem_err)
                        last_error = f"{last_error}\n\n(Could not auto-fix: {gem_err})"
                        break
                    except Exception as gen_err:
                        logger.error("Unexpected error during SQL fix: %s", gen_err)
                        break

        return [], [], current_sql, last_error, MAX_SQL_FIX_ATTEMPTS + 1


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _error_result(
    sql: str,
    error: str,
    attempts: int,
    error_type: str = "other",
) -> dict:
    """Build a standardised error result dict."""
    return {
        "success":     False,
        "sql":         sql,
        "dataframe":   pd.DataFrame(),
        "rows":        [],
        "columns":     [],
        "explanation": "",
        "attempts":    attempts,
        "error":       error,
        "error_type":  error_type,
    }
