"""
ui.py — Streamlit Chat-Style Interface for NL2SQL Query Engine
==============================================================
Features:
  • Chat-style conversation UI with message history
  • Shows: generated SQL, result table, plain-English explanation
  • Sidebar: DB connection status, schema explorer, query history
  • Fun "Do Not Click 🚀" antigravity easter egg button
  • Example queries to get started quickly
"""

import os
import streamlit as st
import pandas as pd
import time

from db_connector import DatabaseConnector
from query_generator import QueryGenerator
from query_executor import QueryExecutor
from utils import QueryHistory, setup_logger

logger = setup_logger("ui")

# ─── Page Config ─────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="NL2SQL · Gemini Powered",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── Custom CSS ───────────────────────────────────────────────────────────────

st.markdown(
    """
<style>
/* ── Google Font ── */
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');

html, body, [class*="css"] {
    font-family: 'Inter', sans-serif;
}

/* ── Global Background ── */
.stApp {
    background: linear-gradient(135deg, #0f0f1a 0%, #1a1a2e 50%, #16213e 100%);
    min-height: 100vh;
}

/* ── Header ── */
.main-header {
    background: linear-gradient(90deg, #7c3aed, #2563eb, #0891b2);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    background-clip: text;
    font-size: 2.8rem;
    font-weight: 800;
    letter-spacing: -1px;
    margin-bottom: 0;
}

.sub-header {
    color: #94a3b8;
    font-size: 1rem;
    margin-top: 0;
    margin-bottom: 2rem;
    font-weight: 400;
}

/* ── Chat Messages ── */
.user-message {
    background: linear-gradient(135deg, #1e293b, #0f172a);
    border: 1px solid #334155;
    border-left: 4px solid #7c3aed;
    border-radius: 12px;
    padding: 14px 18px;
    margin: 12px 0;
    color: #e2e8f0;
    font-size: 0.97rem;
}

.assistant-message {
    background: linear-gradient(135deg, #0f2027, #203a43, #2c5364);
    border: 1px solid #1e3a5f;
    border-left: 4px solid #0891b2;
    border-radius: 12px;
    padding: 16px 20px;
    margin: 12px 0;
    color: #e2e8f0;
}

/* ── SQL Code Block ── */
.sql-block {
    background: #020817;
    border: 1px solid #1e3a5f;
    border-radius: 8px;
    padding: 14px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.85rem;
    color: #38bdf8;
    overflow-x: auto;
    margin: 8px 0;
}

/* ── Status Badges ── */
.badge-success {
    background: #052e16;
    color: #4ade80;
    border: 1px solid #166534;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
}

.badge-error {
    background: #2d0a0a;
    color: #f87171;
    border: 1px solid #7f1d1d;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
}

.badge-info {
    background: #0c1a2e;
    color: #60a5fa;
    border: 1px solid #1d4ed8;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 600;
}

/* ── Stat Cards ── */
.stat-card {
    background: linear-gradient(135deg, #1e293b, #0f172a);
    border: 1px solid #334155;
    border-radius: 10px;
    padding: 14px;
    text-align: center;
    margin: 4px 0;
}

.stat-number {
    font-size: 1.8rem;
    font-weight: 700;
    color: #7c3aed;
}

.stat-label {
    font-size: 0.75rem;
    color: #94a3b8;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

/* ── Example Query Pills ── */
.example-pill {
    background: linear-gradient(135deg, #1e293b, #0f172a);
    border: 1px solid #7c3aed44;
    border-radius: 999px;
    padding: 6px 14px;
    font-size: 0.82rem;
    color: #a78bfa;
    display: inline-block;
    margin: 3px;
    cursor: pointer;
    transition: all 0.2s;
}

/* ── Sidebar ── */
section[data-testid="stSidebar"] {
    background: #0f172a !important;
    border-right: 1px solid #1e293b;
}

/* ── Input ── */
.stTextArea textarea {
    background: #1e293b !important;
    color: #e2e8f0 !important;
    border: 1.5px solid #334155 !important;
    border-radius: 10px !important;
    font-family: 'Inter', sans-serif;
    font-size: 0.95rem;
}

.stTextArea textarea:focus {
    border-color: #7c3aed !important;
    box-shadow: 0 0 0 3px #7c3aed22 !important;
}

/* ── Button ── */
.stButton > button {
    background: linear-gradient(135deg, #7c3aed, #2563eb) !important;
    color: white !important;
    border: none !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    padding: 0.5rem 1.5rem !important;
    transition: all 0.2s !important;
}

.stButton > button:hover {
    transform: translateY(-1px) !important;
    box-shadow: 0 6px 20px #7c3aed55 !important;
}

/* ── Antigravity button ── */
.antigravity-btn > button {
    background: linear-gradient(135deg, #dc2626, #ea580c) !important;
    animation: pulse 2s infinite;
}

@keyframes pulse {
    0%, 100% { box-shadow: 0 0 10px #dc262666; }
    50%       { box-shadow: 0 0 25px #dc2626aa; }
}

/* ── Divider ── */
hr {
    border-color: #1e293b !important;
    margin: 1.5rem 0 !important;
}

/* ── Spinner ── */
.stSpinner > div {
    border-top-color: #7c3aed !important;
}

/* ── Dataframe ── */
.stDataFrame {
    border-radius: 10px;
    overflow: hidden;
}

/* ── Expander ── */
.streamlit-expanderHeader {
    background: #1e293b !important;
    color: #94a3b8 !important;
    border-radius: 8px !important;
}
</style>
""",
    unsafe_allow_html=True,
)

# ─── Session State Init ───────────────────────────────────────────────────────

def _init_session() -> None:
    """Initialise Streamlit session state defaults on first load."""
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "history" not in st.session_state:
        st.session_state.history = QueryHistory()
    if "db" not in st.session_state:
        st.session_state.db = None
    if "db_error" not in st.session_state:
        st.session_state.db_error = ""
    if "generator" not in st.session_state:
        st.session_state.generator = None
    if "executor" not in st.session_state:
        st.session_state.executor = None
    if "total_queries" not in st.session_state:
        st.session_state.total_queries = 0
    if "successful_queries" not in st.session_state:
        st.session_state.successful_queries = 0
    if "selected_example" not in st.session_state:
        st.session_state.selected_example = ""
    # Track the last error type for UI messaging
    if "last_error_type" not in st.session_state:
        st.session_state.last_error_type = ""
    # Rate limit cooldown: track when user can next submit
    if "cooldown_until" not in st.session_state:
        st.session_state.cooldown_until = 0.0
    # Currently selected model — reads from the correct env var for active provider
    if "selected_model" not in st.session_state:
        _active_provider = os.getenv("LLM_PROVIDER", "openai").lower()
        if _active_provider == "openai":
            st.session_state.selected_model = os.getenv("OPENAI_MODEL", "gpt-3.5-turbo")
        else:
            st.session_state.selected_model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")


_init_session()


# ─── Backend Initialisation (cached) ─────────────────────────────────────────

@st.cache_resource(show_spinner=False)
def init_backend(model: str = "gemini-2.0-flash"):
    """
    Initialise DB + Generator + Executor once per session (cached by Streamlit).
    The model parameter is part of the cache key — changing model clears the cache.
    Returns (db, generator, executor, error_string).
    """
    try:
        db = DatabaseConnector()
        gen = QueryGenerator(model=model)
        exe = QueryExecutor(db, gen)
        return db, gen, exe, ""
    except RuntimeError as e:
        return None, None, None, str(e)
    except Exception as e:
        return None, None, None, f"Unexpected error during initialisation: {e}"


db, generator, executor, init_error = init_backend(st.session_state.selected_model)

if db:
    st.session_state.db = db
    st.session_state.generator = generator
    st.session_state.executor = executor
    st.session_state.db_error = ""
else:
    st.session_state.db_error = init_error


# ─── Sidebar ─────────────────────────────────────────────────────────────────

with st.sidebar:
    # Show active provider
    _prov = os.getenv("LLM_PROVIDER", "openai").upper()
    _prov_icon = "🟢" if _prov == "OPENAI" else "🟣"
    st.markdown("## 🧠 NL2SQL Engine")
    st.markdown(f"*Powered by {_prov_icon} **{_prov}***")
    st.divider()

    # ── Model Selector ────────────────────────────────────────────────────
    st.markdown("### 🤖 Model")

    if _prov == "OPENAI":
        available_models = [
            "gpt-3.5-turbo",   # cheapest — works on free-tier credits
            "gpt-4o-mini",     # better quality, very low cost
            "gpt-4o",          # best quality (paid)
        ]
        quota_help = (
            "⚠️ Quota issue? → "
            "[platform.openai.com/usage](https://platform.openai.com/usage)"
        )
    else:
        available_models = [
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
            "gemini-1.5-flash",
            "gemini-1.5-flash-8b",
        ]
        quota_help = (
            "⚠️ Hit quota? → "
            "[aistudio.google.com](https://aistudio.google.com/app/apikey)"
        )

    _env_model = os.getenv(
        "OPENAI_MODEL" if _prov == "OPENAI" else "GEMINI_MODEL",
        available_models[0],
    )
    selected_model = st.selectbox(
        "Select model:",
        options=available_models,
        index=(
            available_models.index(st.session_state.selected_model)
            if st.session_state.selected_model in available_models
            else (available_models.index(_env_model) if _env_model in available_models else 0)
        ),
        key="model_selector",
    )
    if selected_model != st.session_state.selected_model:
        st.session_state.selected_model = selected_model
        init_backend.clear()
        st.success(f"✅ Switched to `{selected_model}`")
        st.rerun()

    st.caption(quota_help)
    st.divider()

    # ── Connection Status ──────────────────────────────────────────────────
    st.markdown("### 🔌 Connection Status")
    if st.session_state.db and st.session_state.db.is_connected():
        st.success("✅ MySQL Connected", icon="🗄️")
    else:
        st.error("❌ MySQL Disconnected")
        if st.session_state.db_error:
            with st.expander("See error details"):
                st.code(st.session_state.db_error, language="text")
        st.info(
            "**To connect:**\n"
            "1. Update `.env` with your MySQL credentials\n"
            "2. Run `python setup_db.py` to create sample data\n"
            "3. Restart the Streamlit app"
        )

    st.divider()

    # ── Schema Explorer ────────────────────────────────────────────────────
    st.markdown("### 📋 Schema Explorer")
    if st.session_state.db and st.session_state.db.is_connected():
        try:
            schema = st.session_state.db.get_schema()
            for table, cols in schema.items():
                with st.expander(f"📊 {table} ({len(cols)} cols)"):
                    for col in cols:
                        nullable_icon = "○" if col["nullable"] else "●"
                        st.markdown(
                            f"`{nullable_icon}` **{col['name']}** `{col['type']}`"
                        )
        except Exception as e:
            st.warning(f"Could not load schema: {e}")
    else:
        st.caption("Connect to MySQL to see schema.")

    st.divider()

    # ── Stats ──────────────────────────────────────────────────────────────
    st.markdown("### 📈 Session Stats")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown(
            f'<div class="stat-card">'
            f'<div class="stat-number">{st.session_state.total_queries}</div>'
            f'<div class="stat-label">Total</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            f'<div class="stat-card">'
            f'<div class="stat-number">{st.session_state.successful_queries}</div>'
            f'<div class="stat-label">Success</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

    st.divider()

    # ── Query History ──────────────────────────────────────────────────────
    st.markdown("### 🕑 Query History")
    history_items = st.session_state.history.get_all()
    if history_items:
        for item in history_items[:8]:  # show last 8
            icon = "✅" if item["success"] else "❌"
            with st.expander(f"{icon} {item['timestamp']} — {item['question'][:35]}…"):
                st.code(item["sql"], language="sql")
                if item["row_count"]:
                    st.caption(f"Returned {item['row_count']} rows")
                if item["error"]:
                    st.caption(f"Error: {item['error']}")
        if st.button("🗑️ Clear History", use_container_width=True):
            st.session_state.history.clear()
            st.rerun()
    else:
        st.caption("No queries yet. Start asking!")




# ─── Main Area ────────────────────────────────────────────────────────────────

# ── Header ────────────────────────────────────────────────────────────────────
st.markdown(
    '<h1 class="main-header">🧠 NL → SQL Query Engine</h1>',
    unsafe_allow_html=True,
)
st.markdown(
    '<p class="sub-header">Ask anything in plain English · Powered by Google Gemini · Results in seconds</p>',
    unsafe_allow_html=True,
)

# ── Example Queries ───────────────────────────────────────────────────────────
EXAMPLE_QUERIES = [
    "Show top 5 customers by revenue",
    "List all orders from last month",
    "Find total sales per region",
    "Which products have never been ordered?",
    "Show monthly revenue trend",
    "Find customers with more than 3 orders",
    "List top 3 best-selling products",
    "Show average order value by customer",
]

st.markdown("**💡 Try an example:**")
cols = st.columns(4)
for idx, example in enumerate(EXAMPLE_QUERIES):
    with cols[idx % 4]:
        if st.button(example, key=f"ex_{idx}", use_container_width=True):
            st.session_state.selected_example = example

st.divider()

# ── Chat History Display ──────────────────────────────────────────────────────
for msg in st.session_state.messages:
    if msg["role"] == "user":
        st.markdown(
            f'<div class="user-message">💬 <strong>You:</strong> {msg["content"]}</div>',
            unsafe_allow_html=True,
        )
    else:
        with st.container():
            data = msg.get("data", {})
            if data.get("success"):
                st.markdown(
                    f'<div class="assistant-message">',
                    unsafe_allow_html=True,
                )
                # SQL query
                st.markdown("**🔍 Generated SQL:**")
                st.code(data["sql"], language="sql")

                # Metadata row
                c1, c2, c3 = st.columns(3)
                with c1:
                    st.markdown(
                        f'<span class="badge-success">✅ Success</span>',
                        unsafe_allow_html=True,
                    )
                with c2:
                    st.markdown(
                        f'<span class="badge-info">📊 {len(data["rows"])} rows</span>',
                        unsafe_allow_html=True,
                    )
                with c3:
                    st.markdown(
                        f'<span class="badge-info">🔁 {data["attempts"]} attempt(s)</span>',
                        unsafe_allow_html=True,
                    )

                st.markdown("")

                # Result table
                if not data["dataframe"].empty:
                    st.markdown("**📋 Query Results:**")
                    st.dataframe(
                        data["dataframe"],
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.info("Query returned no rows.")

                # Explanation
                if data.get("explanation"):
                    st.markdown("**💡 Explanation:**")
                    st.markdown(
                        f"> {data['explanation']}",
                    )

                st.markdown("</div>", unsafe_allow_html=True)

            else:
                st.markdown(
                    f'<div class="assistant-message">',
                    unsafe_allow_html=True,
                )
                error_type = data.get("error_type", "other")
                error_msg  = data.get("error", "Unknown error occurred.")

                # Show different badges and guidance based on error type
                if error_type == "quota_exhausted":
                    st.markdown(
                        '<span class="badge-error">🚫 Quota Exhausted</span>',
                        unsafe_allow_html=True,
                    )
                    st.error(
                        "**Daily free-tier quota exhausted for this API key.**\n\n"
                        "**Quick fixes:**\n"
                        "1. 🔄 Switch to `gemini-1.5-flash-8b` in the **Model** selector (sidebar) — it has a separate quota\n"
                        "2. 🔑 Get a new API key at [aistudio.google.com](https://aistudio.google.com/app/apikey) and update `.env`\n"
                        "3. ⏰ Wait until midnight Pacific Time for your quota to reset\n"
                        "4. 💳 Upgrade to a paid Gemini API plan for unlimited requests"
                    )
                elif error_type == "rate_limit":
                    st.markdown(
                        '<span class="badge-error">⏳ Rate Limited</span>',
                        unsafe_allow_html=True,
                    )
                    st.warning(
                        "**Per-minute rate limit hit (too many requests).**\n\n"
                        "This is temporary — the countdown timer above will re-enable the button "
                        "once the limit window resets (~60 seconds).\n\n"
                        "💡 Tip: You can also switch to `gemini-1.5-flash-8b` (sidebar) which has a higher RPM limit."
                    )
                elif error_type == "db_error":
                    st.markdown(
                        '<span class="badge-error">❌ Database Error</span>',
                        unsafe_allow_html=True,
                    )
                    if data.get("sql"):
                        st.markdown("**Last attempted SQL:**")
                        st.code(data["sql"], language="sql")
                    st.error(error_msg)
                else:
                    st.markdown(
                        '<span class="badge-error">❌ Error</span>',
                        unsafe_allow_html=True,
                    )
                    if data.get("sql"):
                        st.markdown("**Last attempted SQL:**")
                        st.code(data["sql"], language="sql")
                    st.error(error_msg)

                st.markdown("</div>", unsafe_allow_html=True)

# ── Input Area ────────────────────────────────────────────────────────────────
st.divider()

default_input = st.session_state.selected_example
st.session_state.selected_example = ""   # reset after use

user_input: str = st.text_area(
    "Ask your question:",
    value=default_input,
    placeholder="e.g. Show top 5 customers by total revenue...",
    height=80,
    key="query_input",
    label_visibility="collapsed",
)

# ── Cooldown Gate ─────────────────────────────────────────────────────────────
# After a rate limit error, disable the submit button until the cooldown expires.
cooldown_remaining = max(0, st.session_state.cooldown_until - time.time())
is_in_cooldown = cooldown_remaining > 0

col_submit, col_clear = st.columns([1, 5])
with col_submit:
    submit = st.button(
        f"🚀 Run Query" if not is_in_cooldown else f"⏳ Wait {cooldown_remaining:.0f}s",
        type="primary",
        use_container_width=True,
        disabled=is_in_cooldown,
    )
with col_clear:
    if st.button("🗑️ Clear Chat", use_container_width=False):
        st.session_state.messages = []
        st.session_state.total_queries = 0
        st.session_state.successful_queries = 0
        st.session_state.cooldown_until = 0.0
        st.session_state.last_error_type = ""
        st.rerun()

# Auto-refresh during cooldown so the countdown updates
if is_in_cooldown:
    st.warning(
        f"⏳ **Rate limit cooldown:** Please wait **{cooldown_remaining:.0f} seconds** "
        f"before sending another request. The button will re-enable automatically."
    )
    time.sleep(1)   # wait 1 second then rerun to update the countdown
    st.rerun()

# ── Query Processing ──────────────────────────────────────────────────────────
if submit and user_input.strip():
    if not st.session_state.db or not st.session_state.db.is_connected():
        st.error(
            "⚠️ No database connection. "
            "Please update your `.env` file and restart the app."
        )
    else:
        # Add user message to chat
        st.session_state.messages.append(
            {"role": "user", "content": user_input.strip()}
        )
        st.session_state.total_queries += 1

        spinner_msg = (
            "🧠 Generating SQL with Gemini… (this may take a few seconds with free tier)"
        )
        with st.spinner(spinner_msg):
            start_time = time.time()
            result = st.session_state.executor.run(user_input.strip())
            elapsed = time.time() - start_time

        # ── Handle rate limit / quota errors specifically ──────────────────
        error_type = result.get("error_type", "")
        st.session_state.last_error_type = error_type

        if error_type == "rate_limit":
            # Set a 65-second cooldown (slightly more than the Gemini 60s window)
            st.session_state.cooldown_until = time.time() + 65
        elif error_type == "quota_exhausted":
            # Daily quota — don't set a cooldown (nothing to wait for short-term)
            st.session_state.cooldown_until = 0.0

        # Track success
        if result["success"]:
            st.session_state.successful_queries += 1

        # Add to query history
        st.session_state.history.add(
            question=user_input.strip(),
            sql=result["sql"],
            row_count=len(result.get("rows", [])),
            success=result["success"],
            error=result.get("error", ""),
        )

        # Add assistant message
        st.session_state.messages.append(
            {"role": "assistant", "data": result, "elapsed": elapsed}
        )

        logger.info(
            "Query processed in %.2fs — success=%s rows=%d error_type=%s",
            elapsed,
            result["success"],
            len(result.get("rows", [])),
            error_type,
        )

        st.rerun()

elif submit and not user_input.strip():
    st.warning("⚠️ Please enter a question before running the query.")

# ─── Footer ──────────────────────────────────────────────────────────────────
st.divider()
st.markdown(
    '<div style="text-align:center; color:#475569; font-size:0.8rem;">'
    "Built with ❤️ using Google Gemini · LangChain · Streamlit · MySQL"
    "</div>",
    unsafe_allow_html=True,
)
