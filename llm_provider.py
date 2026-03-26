"""
llm_provider.py — Unified LLM Provider (OpenAI + Gemini)
==========================================================
Abstracts away the underlying LLM provider so the rest of the codebase
(query_generator.py) works identically whether you're using:

  • OpenAI   (GPT-3.5-turbo, GPT-4o-mini, GPT-4o, etc.)
  • Google Gemini (gemini-2.0-flash, gemini-1.5-flash, etc.)

Provider is selected via LLM_PROVIDER in .env:
  LLM_PROVIDER=openai    → uses OPENAI_API_KEY + OPENAI_MODEL
  LLM_PROVIDER=gemini    → uses GEMINI_API_KEY + GEMINI_MODEL

Features:
  • Catches 429 / rate-limit errors from BOTH providers
  • Exponential backoff with retry delay parsing
  • Fallback model chain within each provider
  • Clear, actionable error messages for the UI
"""

import os
import re
import time
import random
from typing import Optional

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel

load_dotenv()

from utils import setup_logger

logger = setup_logger("llm_provider")

# ─── Provider Config ──────────────────────────────────────────────────────────

# Which provider to use — read from .env
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").lower().strip()

# OpenAI config
OPENAI_API_KEY  = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL    = os.getenv("OPENAI_MODEL", "gpt-3.5-turbo")
OPENAI_FALLBACK = ["gpt-3.5-turbo"]   # free-tier safe fallback

# Gemini config
GEMINI_API_KEY  = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL    = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
GEMINI_FALLBACK = [
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash",
    "gemini-1.5-flash-8b",
]

# Retry config
MAX_RETRIES   = 3
BASE_DELAY    = 5.0
MAX_DELAY     = 90.0


# ─── Custom Exceptions ────────────────────────────────────────────────────────

class LLMRateLimitError(Exception):
    """Transient 429 rate limit — retry after a short wait."""
    def __init__(self, msg: str, retry_after: float = 60.0):
        super().__init__(msg)
        self.retry_after = retry_after

class LLMQuotaExhaustedError(Exception):
    """Daily quota exhausted — cannot retry today."""
    pass

class LLMError(Exception):
    """Generic (non-quota) LLM error."""
    pass


# ─── Error Parsing ────────────────────────────────────────────────────────────

def _extract_retry_delay(error: Exception) -> float:
    """Parse the suggested retry delay out of a rate-limit error string."""
    s = str(error)
    # "Please retry in 34.0s" or "retryDelay: '34s'"
    for pattern in [
        r"retry in (\d+(?:\.\d+)?)\s*s",
        r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s",
        r"try again in (\d+(?:\.\d+)?)\s*second",
        r"after (\d+(?:\.\d+)?)\s*second",
        r"Please wait (\d+(?:\.\d+)?) second",
    ]:
        m = re.search(pattern, s, re.IGNORECASE)
        if m:
            return float(m.group(1))
    return BASE_DELAY


def _classify_error(error: Exception) -> tuple[str, float]:
    """
    Return (error_type, retry_delay_seconds).
    error_type: "rate_limit" | "quota_exhausted" | "not_found" | "auth" | "other"
    """
    s = str(error)

    # Auth errors
    if any(k in s for k in ["401", "Incorrect API key", "invalid_api_key",
                              "API key not valid", "UNAUTHENTICATED"]):
        return "auth", 0.0

    # Model not found
    if any(k in s for k in ["404", "NOT_FOUND", "not found for API", "model_not_found"]):
        return "not_found", 0.0

    # Rate limit / quota (both OpenAI and Gemini use 429)
    if any(k in s for k in ["429", "RESOURCE_EXHAUSTED", "rate_limit_exceeded",
                              "RateLimitError", "insufficient_quota", "quota"]):
        delay = _extract_retry_delay(error)

        # Daily exhaustion signals
        if any(k in s for k in ["PerDay", "per_day", "insufficient_quota",
                                  "exceeded your current quota", "billing"]):
            logger.error("Daily/billing quota exhausted.")
            return "quota_exhausted", 86400.0

        logger.warning("Rate limit hit — retry after %.1fs", delay)
        return "rate_limit", delay

    return "other", 0.0


# ─── LangChain LLM Factory ────────────────────────────────────────────────────

def get_langchain_llm(
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> BaseChatModel:
    """
    Return a LangChain chat model for the configured provider.

    Args:
        provider: "openai" or "gemini" (defaults to LLM_PROVIDER env var)
        model:    Model name (defaults to provider default from .env)

    Returns:
        A LangChain BaseChatModel (ChatOpenAI or ChatGoogleGenerativeAI)

    Raises:
        LLMError: If the provider is unknown or the API key is missing.
    """
    prov = (provider or LLM_PROVIDER).lower()

    if prov == "demo":
        raise LLMError(
            "LLM_PROVIDER=demo — using local Demo Mode (no API call)."
        )
    elif prov == "openai":
        return _get_openai_llm(model or OPENAI_MODEL)
    elif prov == "gemini":
        return _get_gemini_llm(model or GEMINI_MODEL)
    else:
        raise LLMError(
            f"Unknown LLM_PROVIDER='{prov}'. "
            "Set LLM_PROVIDER=demo, openai, or gemini in .env"
        )


def _get_openai_llm(model: str) -> BaseChatModel:
    """Create a ChatOpenAI instance."""
    from langchain_openai import ChatOpenAI

    if not OPENAI_API_KEY:
        raise LLMError(
            "OPENAI_API_KEY not found. "
            "Add it to your .env file as: OPENAI_API_KEY=sk-..."
        )

    logger.info("Creating OpenAI LLM — model: %s", model)
    return ChatOpenAI(
        model=model,
        openai_api_key=OPENAI_API_KEY,
        temperature=0.1,          # Low temp → deterministic SQL output
        max_tokens=1024,
        max_retries=0,            # We handle retries ourselves
        timeout=30,
    )


def _get_gemini_llm(model: str) -> BaseChatModel:
    """Create a ChatGoogleGenerativeAI instance."""
    from langchain_google_genai import ChatGoogleGenerativeAI

    if not GEMINI_API_KEY:
        raise LLMError(
            "GEMINI_API_KEY not found. "
            "Add it to your .env file as: GEMINI_API_KEY=AIza..."
        )

    logger.info("Creating Gemini LLM — model: %s", model)
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=GEMINI_API_KEY,
        temperature=0.1,
        max_output_tokens=1024,
        convert_system_message_to_human=True,
        max_retries=0,
        timeout=30,
    )


# ─── Retry-Safe Invoke ────────────────────────────────────────────────────────

def invoke_with_retry(
    chain,
    inputs: dict,
    provider: Optional[str] = None,
) -> str:
    """
    Invoke a LangChain LCEL chain with automatic retry on rate-limit errors.

    Works for BOTH OpenAI and Gemini 429 errors by using the unified
    _classify_error() function.

    Args:
        chain:    A compiled LangChain LCEL runnable (prompt | llm | parser)
        inputs:   Dict of variables to pass to the chain
        provider: "openai" or "gemini" — used only for fallback model selection

    Returns:
        The model's text output.

    Raises:
        LLMRateLimitError      — all retries exhausted
        LLMQuotaExhaustedError — daily quota done / billing issue
        LLMError               — auth failure, model not found, etc.
    """
    prov = (provider or LLM_PROVIDER).lower()
    delay = BASE_DELAY

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = chain.invoke(inputs)
            if attempt > 1:
                logger.info("✅ Succeeded on attempt %d.", attempt)
            return result

        except Exception as e:
            etype, retry_after = _classify_error(e)

            if etype == "rate_limit":
                wait = min(retry_after + random.uniform(0.5, 2.0), MAX_DELAY)
                logger.warning(
                    "⏳ Rate limit on attempt %d/%d — waiting %.1fs…",
                    attempt, MAX_RETRIES, wait,
                )
                time.sleep(wait)
                delay = min(delay * 2, MAX_DELAY)
                continue

            elif etype == "quota_exhausted":
                fallback_models = GEMINI_FALLBACK if prov == "gemini" else OPENAI_FALLBACK
                fallback_result = _try_fallback_models(
                    chain, inputs, prov, fallback_models
                )
                if fallback_result is not None:
                    return fallback_result
                raise LLMQuotaExhaustedError(_quota_exhausted_message(prov)) from e

            elif etype == "auth":
                raise LLMError(
                    f"❌ API key is invalid or not authorised.\n\n"
                    f"Check your {'OPENAI_API_KEY' if prov == 'openai' else 'GEMINI_API_KEY'} "
                    f"in the `.env` file."
                ) from e

            elif etype == "not_found":
                active_model = os.getenv(
                    "OPENAI_MODEL" if prov == "openai" else "GEMINI_MODEL", "unknown"
                )
                raise LLMError(
                    f"❌ Model `{active_model}` not found or not available on your plan.\n\n"
                    f"Change the model in the **sidebar model selector** or update "
                    f"{'OPENAI_MODEL' if prov == 'openai' else 'GEMINI_MODEL'} in `.env`."
                ) from e

            else:
                logger.error("Non-retryable LLM error: %s", e)
                raise LLMError(f"LLM call failed: {e}") from e

    # All attempts exhausted
    raise LLMRateLimitError(
        f"⏳ Rate limit persisted after {MAX_RETRIES} attempts. "
        "Please wait ~60 seconds and try again.",
        retry_after=60.0,
    )


def _try_fallback_models(
    chain, inputs: dict, provider: str, fallback_models: list[str]
) -> Optional[str]:
    """
    Try each fallback model by rebuilding the chain with a different LLM.
    Returns the result string, or None if all fallbacks failed.
    """
    from langchain_core.output_parsers import StrOutputParser

    # We need to rebuild the chain — extract the prompt template from the chain
    # The chain structure is: PromptTemplate | LLM | StrOutputParser
    # We can access the first step (prompt) via chain.steps[0]
    try:
        prompt_step = chain.steps[0]   # PromptTemplate
    except (AttributeError, IndexError):
        logger.warning("Could not extract prompt from chain for fallback.")
        return None

    parser = StrOutputParser()

    for model_name in fallback_models:
        logger.info("🔄 Trying fallback model: %s", model_name)
        try:
            fallback_llm = get_langchain_llm(provider=provider, model=model_name)
            fallback_chain = prompt_step | fallback_llm | parser
            result = fallback_chain.invoke(inputs)
            logger.info("✅ Fallback model '%s' succeeded.", model_name)
            return result
        except Exception as e:
            etype, _ = _classify_error(e)
            if etype in ("rate_limit", "quota_exhausted"):
                logger.warning("Fallback '%s' also limited.", model_name)
                continue
            else:
                logger.warning("Fallback '%s' failed: %s", model_name, e)
                continue

    return None


def _quota_exhausted_message(provider: str) -> str:
    """Return a friendly quota-exhausted error message for the given provider."""
    if provider == "openai":
        return (
            "🚫 **OpenAI quota exhausted or billing limit reached.**\n\n"
            "**What to do:**\n"
            "1. Check your usage at [platform.openai.com/usage](https://platform.openai.com/usage)\n"
            "2. Add billing credits at [platform.openai.com/settings/billing](https://platform.openai.com/settings/billing)\n"
            "3. Or generate a new API key at [platform.openai.com/api-keys](https://platform.openai.com/api-keys)\n"
            "4. Update `OPENAI_API_KEY` in your `.env` file and restart the app."
        )
    else:
        return (
            "🚫 **Gemini daily free-tier quota exhausted.**\n\n"
            "**What to do:**\n"
            "1. Wait until tomorrow (resets at midnight Pacific Time)\n"
            "2. Or get a new key at [aistudio.google.com](https://aistudio.google.com/app/apikey)\n"
            "3. Update `GEMINI_API_KEY` in your `.env` file and restart the app."
        )


# ─── Quick Connectivity Test ─────────────────────────────────────────────────

def quick_test() -> None:
    """Test the configured LLM provider. Run: python llm_provider.py"""
    print(f"Provider : {LLM_PROVIDER.upper()}")
    print(f"Model    : {OPENAI_MODEL if LLM_PROVIDER == 'openai' else GEMINI_MODEL}")
    print("Testing connectivity…")

    from langchain_core.prompts import PromptTemplate
    from langchain_core.output_parsers import StrOutputParser

    prompt = PromptTemplate.from_template("Reply with exactly: 'Connected!'  Question: {q}")
    llm    = get_langchain_llm()
    chain  = prompt | llm | StrOutputParser()

    try:
        result = invoke_with_retry(chain, {"q": "are you there?"})
        print(f"✅ Response: {result}")
    except LLMQuotaExhaustedError as e:
        print(f"🚫 Quota exhausted: {e}")
    except LLMRateLimitError as e:
        print(f"⏳ Rate limited (retry after {e.retry_after}s): {e}")
    except LLMError as e:
        print(f"❌ Error: {e}")


if __name__ == "__main__":
    quick_test()
