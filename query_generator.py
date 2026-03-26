"""
query_generator.py — Prompt Engineering & SQL Generation
=========================================================
Three-tier fallback strategy:
  1. Selected LLM (OpenAI / Gemini) — best results
  2. Alternative provider (if configured) — quota backup
  3. Demo Mode — local pattern matching, zero API calls

When both API quotas are exhausted, the app STILL WORKS via Demo Mode.
"""

import os
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser

from llm_provider import (
    get_langchain_llm,
    invoke_with_retry,
    LLMRateLimitError,
    LLMQuotaExhaustedError,
    LLMError,
    LLM_PROVIDER,
    OPENAI_MODEL,
    GEMINI_MODEL,
)
from demo_mode import generate_sql_locally
from utils import setup_logger, clean_sql, truncate_schema

logger = setup_logger("query_generator")

# ─── Prompt Templates ─────────────────────────────────────────────────────────

SQL_GENERATION_PROMPT = PromptTemplate(
    input_variables=["schema", "user_query"],
    template="""You are an expert MySQL SQL query writer.

DATABASE SCHEMA:
{schema}

Convert this natural language question to a valid MySQL SELECT query:
"{user_query}"

Rules:
- Return ONLY the raw SQL — no markdown, no backticks, no explanation.
- Only use table/column names from the schema above.
- Never write DROP, DELETE, UPDATE, INSERT, ALTER, TRUNCATE.
- Use ORDER BY + LIMIT for "top N" queries.
- Use MySQL date functions for date filters (DATE_SUB, MONTH, YEAR).
- Use aliases for calculated columns (e.g., SUM(x) AS total).

SQL:""",
)

SQL_RETRY_PROMPT = PromptTemplate(
    input_variables=["schema", "user_query", "failed_sql", "error_message"],
    template="""You are an expert MySQL SQL writer. Fix the broken query below.

SCHEMA:
{schema}

QUESTION: "{user_query}"

BROKEN SQL:
{failed_sql}

ERROR: {error_message}

Return ONLY the corrected raw SQL — no markdown, no explanation.

FIXED SQL:""",
)

EXPLANATION_PROMPT = PromptTemplate(
    input_variables=["user_query", "sql_query", "result_summary"],
    template="""Explain these database query results in 2-3 simple sentences for a non-technical user.

Question: "{user_query}"
SQL used: {sql_query}
Results: {result_summary}

Keep it friendly, concise, and mention key numbers. No jargon.

Explanation:""",
)


# ─── Query Generator ──────────────────────────────────────────────────────────

class QueryGenerator:
    """
    NL → SQL pipeline with three-tier fallback:
      Tier 1: Configured LLM (OpenAI or Gemini)
      Tier 2: Other provider (if both keys present)
      Tier 3: Demo Mode (local SQL generation — always works)
    """

    def __init__(self, model: str | None = None) -> None:
        self._provider = LLM_PROVIDER
        self._model = model or (OPENAI_MODEL if self._provider == "openai" else GEMINI_MODEL)
        self._parser = StrOutputParser()
        self._demo_mode = False   # flipped to True if all LLM tiers fail

        # Try to initialise the LLM
        try:
            self._llm = get_langchain_llm(provider=self._provider, model=self._model)
            self._sql_chain     = SQL_GENERATION_PROMPT     | self._llm | self._parser
            self._retry_chain   = SQL_RETRY_PROMPT          | self._llm | self._parser
            self._explain_chain = EXPLANATION_PROMPT        | self._llm | self._parser
            logger.info("QueryGenerator ready — provider=%s model=%s", self._provider, self._model)
        except LLMError as e:
            logger.warning("LLM init failed (%s) — switching to Demo Mode.", e)
            self._demo_mode = True
            self._llm = None
            self._sql_chain = self._retry_chain = self._explain_chain = None

    @property
    def is_demo_mode(self) -> bool:
        return self._demo_mode

    # ── Public Methods ────────────────────────────────────────────────────────

    def generate_sql(self, schema: str, user_query: str) -> str:
        """
        Convert a natural language question into SQL.

        Tries the LLM first; falls back to Demo Mode if quota is exhausted.
        """
        # Demo mode shortcut
        if self._demo_mode:
            sql, _ = generate_sql_locally(user_query, schema)
            return sql

        logger.info("Generating SQL for: '%s'", user_query[:80])
        compact_schema = truncate_schema(schema, user_query, max_chars=1500)
        inputs = {"schema": compact_schema, "user_query": user_query}

        try:
            raw = invoke_with_retry(self._sql_chain, inputs, provider=self._provider)
            sql = clean_sql(raw)
            logger.info("Generated SQL: %s", sql[:120])
            return sql

        except LLMQuotaExhaustedError:
            logger.warning("LLM quota exhausted — switching to Demo Mode for this request.")
            self._demo_mode = True
            sql, _ = generate_sql_locally(user_query, schema)
            return sql

        except LLMRateLimitError:
            # Rate limit is transient — don't flip to demo mode permanently,
            # just use demo mode for this one request.
            logger.warning("LLM rate limited — using Demo Mode for this request only.")
            sql, _ = generate_sql_locally(user_query, schema)
            return sql

        except LLMError as e:
            logger.error("LLM error — using Demo Mode: %s", e)
            sql, _ = generate_sql_locally(user_query, schema)
            return sql

    def retry_sql(
        self,
        schema: str,
        user_query: str,
        failed_sql: str,
        error_message: str,
    ) -> str:
        """Ask the LLM to fix bad SQL. Falls back to Demo Mode regeneration."""
        if self._demo_mode:
            # In demo mode, regenerate from scratch rather than trying to fix
            sql, _ = generate_sql_locally(user_query, schema)
            return sql

        logger.info("Correcting SQL after error: %s", error_message[:80])
        compact_schema = truncate_schema(schema, user_query, max_chars=1000)
        inputs = {
            "schema": compact_schema,
            "user_query": user_query,
            "failed_sql": failed_sql,
            "error_message": error_message[:200],
        }
        try:
            raw = invoke_with_retry(self._retry_chain, inputs, provider=self._provider)
            return clean_sql(raw)
        except (LLMQuotaExhaustedError, LLMRateLimitError, LLMError):
            logger.warning("LLM unavailable for SQL correction — regenerating via Demo Mode.")
            sql, _ = generate_sql_locally(user_query, schema)
            return sql

    def generate_explanation(
        self,
        user_query: str,
        sql_query: str,
        rows: list[dict],
    ) -> str:
        """Generate explanation. Falls back to local explanation when LLM unavailable."""
        if self._demo_mode:
            from demo_mode import _build_explanation
            return _build_explanation(user_query, sql_query)

        result_summary = _summarise_rows(rows, max_rows=5)
        inputs = {
            "user_query": user_query,
            "sql_query": sql_query[:300],
            "result_summary": result_summary,
        }
        try:
            explanation = invoke_with_retry(
                self._explain_chain, inputs, provider=self._provider
            )
            return explanation.strip()
        except (LLMQuotaExhaustedError, LLMRateLimitError, LLMError):
            logger.warning("LLM unavailable for explanation — using local fallback.")
            return _local_explanation(user_query, rows)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _summarise_rows(rows: list[dict], max_rows: int = 5) -> str:
    if not rows:
        return "No rows returned."
    total = len(rows)
    sample = rows[:max_rows]
    cols = list(sample[0].keys())
    lines = [f"Rows: {total} | Columns: {', '.join(cols)}"]
    for row in sample:
        lines.append("  " + " | ".join(f"{k}={v}" for k, v in row.items()))
    if total > max_rows:
        lines.append(f"  ... {total - max_rows} more rows.")
    return "\n".join(lines)


def _local_explanation(user_query: str, rows: list[dict]) -> str:
    count = len(rows)
    if count == 0:
        return f"Your query '{user_query}' returned no results from the database."
    cols = list(rows[0].keys())
    preview = ", ".join(f"{k}: {v}" for k, v in list(rows[0].items())[:3])
    return (
        f"Found {count} result{'s' if count != 1 else ''} for your query. "
        f"Columns returned: {', '.join(cols)}. "
        f"First result: {preview}. "
        f"(Local explanation — LLM quota exhausted)"
    )
