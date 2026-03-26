"""
main.py — Entry Point for NL2SQL Query Engine
==============================================
Launches the Streamlit app via subprocess OR can be used as a
Python module to run pipeline queries programmatically.

Run:
    streamlit run ui.py
    -- OR --
    python main.py
"""

import subprocess
import sys
import os
from pathlib import Path
from dotenv import load_dotenv

# ─── Load .env first ──────────────────────────────────────────────────────────
load_dotenv()


def check_environment() -> list[str]:
    """
    Verify that required environment variables are set.
    Returns a list of missing variable names (empty list = all good).
    """
    required = ["GEMINI_API_KEY", "DB_HOST", "DB_USER", "DB_NAME"]
    missing = [var for var in required if not os.getenv(var)]
    return missing


def run_streamlit() -> None:
    """Launch the Streamlit UI."""
    ui_path = Path(__file__).parent / "ui.py"
    print("🚀 Launching NL2SQL Streamlit UI…")
    print(f"   File : {ui_path}")
    print("   URL  : http://localhost:8501\n")

    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", str(ui_path), "--server.headless=false"],
        check=True,
    )


def run_cli_demo() -> None:
    """
    Run a quick CLI demo — useful for testing without the UI.
    Connects to MySQL, generates SQL, and prints results.
    """
    from db_connector import DatabaseConnector
    from query_generator import QueryGenerator
    from query_executor import QueryExecutor

    DEMO_QUERIES = [
        "Show top 5 customers by revenue",
        "List all orders from last month",
        "Find total sales per region",
    ]

    print("\n" + "=" * 60)
    print("  🧠  NL2SQL Engine — CLI Demo")
    print("=" * 60 + "\n")

    try:
        db = DatabaseConnector()
        gen = QueryGenerator()
        exe = QueryExecutor(db, gen)
    except Exception as e:
        print(f"❌ Initialisation failed: {e}")
        sys.exit(1)

    for question in DEMO_QUERIES:
        print(f"❓ Question: {question}")
        print("-" * 50)
        result = exe.run(question)

        if result["success"]:
            print(f"🔍 SQL:\n{result['sql']}\n")
            print(f"📊 Rows returned: {len(result['rows'])}")
            if result["rows"]:
                # Print first 3 rows
                for row in result["rows"][:3]:
                    print(f"   {row}")
            print(f"\n💡 Explanation:\n{result['explanation']}")
        else:
            print(f"❌ Error: {result['error']}")

        print("\n" + "=" * 60 + "\n")


if __name__ == "__main__":
    # ── Pre-flight checks ────────────────────────────────────────────────────
    missing = check_environment()
    if missing:
        print(f"⚠️  Missing environment variables: {', '.join(missing)}")
        print("   Please update your .env file and try again.")
        sys.exit(1)

    # ── Argument parsing ──────────────────────────────────────────────────────
    mode = sys.argv[1] if len(sys.argv) > 1 else "ui"

    if mode == "demo":
        run_cli_demo()
    else:
        run_streamlit()
