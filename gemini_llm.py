"""
gemini_llm.py — Robust Google Gemini API Wrapper
==================================================
Handles ALL Gemini API error scenarios gracefully:

  • RateLimitError  — per-minute quota (429 RPM): retry with backoff
  • QuotaExhaustedError — daily free-tier exhausted: fail fast with clear message
  • Exponential backoff that respects the 'retryAfter' hint from the API response
  • Model fallback chain: try preferred → fallback models in order
  • LangChain-compatible wrapper with the same retry guarantees
  • Environment-driven model selection via GEMINI_MODEL in .env

Root Cause of 429 errors:
  - Free tier allows ~15 RPM (requests per minute) and ~1500 RPD (requests per day)
  - "limit: 0" in error = current-minute quota window is empty → wait ~60s
  - Daily exhaustion = wait until midnight Pacific Time
  - Solution: parse retryDelay from error, wait exactly that long, then retry
"""

import os
import re
import time
import random
from typing import Optional

from google import genai
from google.genai import types as genai_types
from google.genai.errors import ClientError
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

from utils import setup_logger

load_dotenv()

logger = setup_logger("gemini_llm")

# ─── Configuration ────────────────────────────────────────────────────────────

# Preferred model — read from .env, defaults to gemini-2.0-flash
# You can set GEMINI_MODEL=gemini-1.5-flash or gemini-1.5-pro in .env
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# Fallback model chain — tried in order if preferred model fails
# Note: gemini-1.5-pro was removed from v1beta API (returns 404)
FALLBACK_MODELS = [
    "gemini-2.0-flash-lite",  # lightest 2.0 model, good quota
    "gemini-1.5-flash",       # reliable free-tier alternative
    "gemini-1.5-flash-8b",    # highest free-tier quota
]

# Retry configuration
MAX_RETRIES   = 4        # total attempts (1 original + 3 retries)
BASE_DELAY    = 5        # seconds — starting backoff delay
MAX_DELAY     = 120      # seconds — maximum single wait
JITTER_RANGE  = 2        # seconds — random jitter to avoid thundering herd


# ─── Custom Exception Classes ─────────────────────────────────────────────────

class GeminiRateLimitError(Exception):
    """
    Raised when Gemini returns 429 for a per-minute rate limit.
    This is TRANSIENT — retrying after the suggested delay will succeed.

    Attributes:
        retry_after_seconds: How many seconds to wait before retrying.
    """
    def __init__(self, message: str, retry_after_seconds: float = 60.0):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class GeminiQuotaExhaustedError(Exception):
    """
    Raised when the DAILY free-tier quota is completely exhausted.
    This is NOT transient — retrying will NOT help until the next day.

    The user needs to:
      1. Wait until ~midnight Pacific Time for quota reset
      2. OR upgrade to a paid Gemini API plan
      3. OR generate a new API key at aistudio.google.com
    """
    pass


class GeminiAPIError(Exception):
    """Generic Gemini API error (non-quota related)."""
    pass


# ─── Error Parsing Utilities ──────────────────────────────────────────────────

def extract_retry_delay(error: Exception) -> float:
    """
    Parse the suggested retry delay from a Gemini 429 error response.

    The API kindly tells us exactly how long to wait:
        'retryDelay': '34s'   →  34.0 seconds
        'retryDelay': '1m30s' →  90.0 seconds

    Falls back to BASE_DELAY if we can't parse the hint.

    Args:
        error: Any exception (we'll inspect its string representation)

    Returns:
        Retry delay in seconds as a float.
    """
    error_str = str(error)

    # Pattern 1: 'retryDelay': '34s'  or  'retryDelay': '34.5s'
    match = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s['\"]", error_str)
    if match:
        delay = float(match.group(1))
        logger.debug("Parsed retry delay from API hint: %.1fs", delay)
        return delay

    # Pattern 2: 'Please retry in X.Xs.' in the message text
    match = re.search(r"[Rr]etry in (\d+(?:\.\d+)?)s", error_str)
    if match:
        delay = float(match.group(1))
        logger.debug("Parsed retry delay from message text: %.1fs", delay)
        return delay

    logger.debug("Could not parse retry delay, using base delay: %ds", BASE_DELAY)
    return float(BASE_DELAY)


def is_daily_quota_exhausted(error: Exception) -> bool:
    """
    Detect whether the 429 is a DAILY quota exhaustion vs. a per-minute rate limit.

    Indicators of daily exhaustion in the error message:
      • 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'
      • 'limit: 0' — remaining quota is literally zero
      • retryDelay is very long (> 3600 seconds = 1 hour)

    Returns:
        True  → daily quota is exhausted (no point retrying now)
        False → per-minute rate limit (retry after a short delay)
    """
    error_str = str(error)

    # Strongest signal: daily quota violation explicitly mentioned
    if "PerDay" in error_str or "per_day" in error_str.lower():
        return True

    # retryDelay > 1 hour also indicates daily exhaustion
    delay = extract_retry_delay(error)
    if delay > 3600:
        return True

    return False


def classify_gemini_error(error: Exception) -> tuple[str, float]:
    """
    Classify a Gemini error and return (error_type, retry_after_seconds).

    Returns:
        ("rate_limit", 60.0)        — per-minute, retry after delay
        ("quota_exhausted", 86400)  — daily, don't retry today
        ("other", 0.0)              — non-quota error
    """
    error_str = str(error)

    if "429" in error_str or "RESOURCE_EXHAUSTED" in error_str:
        retry_delay = extract_retry_delay(error)
        if is_daily_quota_exhausted(error):
            logger.error("Daily Gemini quota exhausted — will reset at midnight Pacific.")
            return "quota_exhausted", 86400.0
        else:
            logger.warning("Gemini rate limit hit — retry after %.1fs", retry_delay)
            return "rate_limit", retry_delay

    return "other", 0.0


# ─── Native Gemini Wrapper ────────────────────────────────────────────────────

class GeminiLLM:
    """
    Production-ready wrapper around the google.genai SDK.

    Features:
      - Classifies 429 errors as rate_limit vs. quota_exhausted
      - Exponential backoff + jitter for rate limit retries
      - Model fallback chain for quota exhaustion
      - Respects the retry delay hint from the API response
      - Clear, actionable error messages for users

    Usage:
        llm = GeminiLLM()
        response = llm.generate_with_retry("Your prompt here")
    """

    def __init__(self, model: str = DEFAULT_MODEL) -> None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "GEMINI_API_KEY not found. "
                "Set it in your .env file or as an environment variable."
            )

        self._api_key = api_key
        self._client = genai.Client(api_key=api_key)
        self.model_name = model
        self._config = genai_types.GenerateContentConfig(
            temperature=0.1,       # Low temperature → deterministic SQL output
            top_p=0.95,
            max_output_tokens=1024,  # Reduced from 2048 to save tokens
        )
        logger.info("GeminiLLM initialised — preferred model: %s", model)

    # ── Core Call (single attempt, no retry) ─────────────────────────────────

    def _call_model(self, prompt: str, model: Optional[str] = None) -> str:
        """
        Make a single API call to the specified model.
        Raises GeminiRateLimitError, GeminiQuotaExhaustedError, or GeminiAPIError.
        """
        target_model = model or self.model_name
        try:
            logger.debug("Calling model=%s prompt_len=%d", target_model, len(prompt))
            response = self._client.models.generate_content(
                model=target_model,
                contents=prompt,
                config=self._config,
            )
            text = response.text.strip()
            logger.debug("Response received: %d chars", len(text))
            return text

        except ClientError as e:
            error_type, retry_after = classify_gemini_error(e)

            if error_type == "quota_exhausted":
                raise GeminiQuotaExhaustedError(
                    f"Daily free-tier quota exhausted for model '{target_model}'. "
                    f"Quota resets at midnight Pacific Time. "
                    f"Go to https://aistudio.google.com to get a fresh API key."
                ) from e
            elif error_type == "rate_limit":
                raise GeminiRateLimitError(
                    f"Rate limit hit for model '{target_model}'. "
                    f"Retry after {retry_after:.0f} seconds.",
                    retry_after_seconds=retry_after,
                ) from e
            else:
                raise GeminiAPIError(f"Gemini API error: {e}") from e

        except Exception as e:
            raise GeminiAPIError(f"Unexpected Gemini error: {e}") from e

    # ── Smart Retry with Exponential Backoff ──────────────────────────────────

    def generate_with_retry(self, prompt: str) -> str:
        """
        Generate a response with automatic retry on rate limits.

        Strategy:
          1. Try preferred model
          2. On rate limit: wait (respecting API's retryDelay hint) and retry
          3. On quota exhaustion: try fallback models in the FALLBACK_MODELS list
          4. If all models exhausted: raise GeminiQuotaExhaustedError

        Args:
            prompt: The full prompt string to send.

        Returns:
            Model's text response.

        Raises:
            GeminiQuotaExhaustedError — daily quota done, no fallback worked
            GeminiAPIError            — non-quota error
        """
        # ── Step 1: Try preferred model with retry ─────────────────────────
        delay = BASE_DELAY
        last_rate_limit_error: Optional[GeminiRateLimitError] = None

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                return self._call_model(prompt, model=self.model_name)

            except GeminiRateLimitError as e:
                # Per-minute limit: wait the suggested delay, then retry
                last_rate_limit_error = e
                wait = min(e.retry_after_seconds + random.uniform(0, JITTER_RANGE), MAX_DELAY)
                logger.warning(
                    "Rate limit on attempt %d/%d [%s] — waiting %.1fs…",
                    attempt, MAX_RETRIES, self.model_name, wait,
                )
                time.sleep(wait)
                # Exponential backoff for subsequent retries (in case first delay isn't enough)
                delay = min(delay * 2, MAX_DELAY)

            except GeminiQuotaExhaustedError:
                # Daily quota done — immediately try fallbacks, don't loop
                logger.warning(
                    "Daily quota exhausted for '%s' — trying fallback models.",
                    self.model_name,
                )
                break

            except GeminiAPIError as e:
                logger.error("Non-quota Gemini error: %s", e)
                raise

        # ── Step 2: Try fallback models ────────────────────────────────────
        for fallback_model in FALLBACK_MODELS:
            if fallback_model == self.model_name:
                continue  # Don't retry the same model

            logger.info("Trying fallback model: %s", fallback_model)
            try:
                result = self._call_model(prompt, model=fallback_model)
                logger.info("Fallback model '%s' succeeded.", fallback_model)
                return result
            except GeminiRateLimitError as e:
                wait = min(e.retry_after_seconds + random.uniform(0, JITTER_RANGE), MAX_DELAY)
                logger.warning("Fallback model '%s' also rate limited. Waiting %.1fs…", fallback_model, wait)
                time.sleep(wait)
                try:
                    result = self._call_model(prompt, model=fallback_model)
                    logger.info("Fallback model '%s' succeeded on retry.", fallback_model)
                    return result
                except Exception:
                    logger.warning("Fallback model '%s' failed on retry.", fallback_model)
                    continue
            except GeminiQuotaExhaustedError:
                logger.warning("Fallback model '%s' also quota exhausted.", fallback_model)
                continue
            except GeminiAPIError as e:
                logger.error("Fallback model '%s' error: %s", fallback_model, e)
                continue

        # ── Step 3: All models failed ──────────────────────────────────────
        raise GeminiQuotaExhaustedError(
            "⚠️ All Gemini models have hit their daily free-tier quota limits.\n\n"
            "Solutions:\n"
            "  1. Wait until tomorrow (quota resets at midnight Pacific Time)\n"
            "  2. Get a new API key at: https://aistudio.google.com/app/apikey\n"
            "  3. Upgrade to a paid Gemini API plan for higher limits\n\n"
            "Update GEMINI_API_KEY in your .env file and restart the app."
        )

    # ── Simple generate (for backward compatibility) ──────────────────────────

    def generate(self, prompt: str) -> str:
        """Single attempt generate — use generate_with_retry() in production."""
        return self._call_model(prompt)


# ─── LangChain-Compatible Wrapper ────────────────────────────────────────────

def get_langchain_llm(model: str = DEFAULT_MODEL) -> ChatGoogleGenerativeAI:
    """
    Return a LangChain ChatGoogleGenerativeAI instance configured for the project.

    Note: LangChain's own error handling doesn't retry on 429s. Retry logic
    is implemented at the QueryGenerator level instead (see query_generator.py).

    Args:
        model: Gemini model name. Reads GEMINI_MODEL from .env by default.

    Returns:
        ChatGoogleGenerativeAI ready for use in LangChain LCEL chains.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise EnvironmentError("GEMINI_API_KEY not found in .env")

    logger.info("Creating LangChain LLM — model: %s", model)
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=api_key,
        temperature=0.1,
        max_output_tokens=1024,     # Reduced to conserve free-tier tokens
        convert_system_message_to_human=True,
        timeout=30,                 # 30s timeout per request
        max_retries=0,              # Disable LangChain's own retry — we handle it
    )


def quick_test() -> None:
    """Verify Gemini connectivity. Run: python gemini_llm.py"""
    print(f"Testing model: {DEFAULT_MODEL}")
    llm = GeminiLLM()
    try:
        response = llm.generate_with_retry("Reply with exactly: 'Gemini connected!'")
        print(f"✅ Success: {response}")
    except GeminiQuotaExhaustedError as e:
        print(f"⚠️  Quota exhausted: {e}")
    except GeminiRateLimitError as e:
        print(f"⏳ Rate limited (retry after {e.retry_after_seconds}s): {e}")
    except Exception as e:
        print(f"❌ Error: {e}")


if __name__ == "__main__":
    quick_test()
