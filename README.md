# 🧠 LLM-Powered Natural Language to SQL Query Engine

> **Ask in plain English. Get SQL. See results. Understand everything.**  
> Built with Google Gemini · LangChain · MySQL · Streamlit

---

## 🎬 What It Does

| You type | Engine does | You see |
|---|---|---|
| `Show top 5 customers by revenue` | Generates SQL via Gemini | Results table + SQL + explanation |
| `List orders from last month` | Schema-aware SQL generation | Filtered rows instantly |
| `Total sales per region` | Aggregation query | Grouped results |

---

## 📂 Project Structure

```
llm_project/
├── main.py            ← Entry point (launches Streamlit or CLI demo)
├── gemini_llm.py      ← Google Gemini API wrapper (with retry + LangChain)
├── db_connector.py    ← MySQL connection + schema extraction
├── query_generator.py ← Prompt engineering + SQL generation
├── query_executor.py  ← Safe SQL execution + retry loop
├── ui.py              ← Streamlit chat-style interface
├── utils.py           ← Logging, safety checks, history, formatting
├── setup_db.py        ← Creates sample MySQL database & data
├── requirements.txt   ← Python dependencies
├── .env               ← Your secrets (API key, DB credentials)
└── .env.example       ← Template for .env
```

---

## ⚙️ Setup Instructions

### Step 1 — Clone / Navigate to Project

```bash
cd ~/Desktop/llm_project
```

### Step 2 — Create a Virtual Environment

```bash
python3 -m venv venv
source venv/bin/activate       # macOS / Linux
# OR
venv\Scripts\activate          # Windows
```

### Step 3 — Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 4 — Configure Environment Variables

Edit **`.env`** in the project root:

```env
# Google Gemini API Key
GEMINI_API_KEY=AIzaSyDfu__aanfciaPJ0MFOoteBECWUHwCWzmU   # ← already set!

# MySQL Credentials
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_mysql_root_password   # ← update this!
DB_NAME=nl2sql_db
```

> **How to get a Gemini API key:**  
> 1. Go to [https://aistudio.google.com/](https://aistudio.google.com/)  
> 2. Click **"Get API Key"** → Create key  
> 3. Paste it in `.env` as `GEMINI_API_KEY`

### Step 5 — Start MySQL & Create Sample Database

Make sure MySQL is running, then:

```bash
# Install MySQL if needed (macOS):
brew install mysql && brew services start mysql

# Set your MySQL root password, then run:
python setup_db.py
```

This creates the `nl2sql_db` database with these tables:
- **customers** — 10 customers with name, region, revenue
- **products** — 12 products with categories and prices
- **orders** — 15 orders with dates and statuses
- **order_items** — 29 line items linking orders to products

### Step 6 — Launch the App 🚀

```bash
streamlit run ui.py
```

App opens at **http://localhost:8501**

---

## 🧪 Example Queries to Try

```
Show top 5 customers by revenue
List all orders from last month
Find total sales per region
Which products have never been ordered?
Show monthly revenue trend for 2025
Find customers with more than 2 orders
List top 3 best-selling products
Show average order value by customer
Count orders by status
Show all delivered orders in February 2025
```

---

## 🔒 Security Features

- **Blocked keywords**: DROP, DELETE, TRUNCATE, ALTER, INSERT, UPDATE, CREATE, GRANT, REVOKE
- **Pattern matching**: Detects SQL injection patterns (`--`, `/* */`)
- **Read-only execution**: Only SELECT queries pass the safety gate
- **Error sandboxing**: DB errors are caught and shown as friendly messages

---

## 🔁 Retry Mechanism

When Gemini generates invalid SQL:
1. The error message from MySQL is captured
2. It's fed back to Gemini along with the original question
3. Gemini generates a corrected SQL query
4. Up to **2 retry attempts** before showing an error to the user

---

## 📊 UI Features

| Feature | Description |
|---|---|
| 💬 Chat interface | Conversation-style history |
| 🔍 SQL display | Syntax-highlighted generated query |
| 📋 Results table | Sortable, filterable dataframe |
| 💡 Explanation | Plain-English summary of results |
| 📊 Schema explorer | Live sidebar showing all tables/columns |
| 🕑 Query history | Last 8 queries with SQL + row counts |
| 📈 Session stats | Total vs. successful query counters |
| 🚀 Easter egg | "Do not click this" → `import antigravity` |

---

## 🛠️ CLI Demo Mode (no browser needed)

```bash
python main.py demo
```

Runs 3 test queries and prints results directly in the terminal.

---

## 🧠 Prompt Engineering Design

### SQL Generation Prompt
- Passes complete database schema as context
- Enforces read-only output (no DDL/DML)
- Handles date functions, JOINs, aggregations, TOP-N queries
- Low temperature (0.1) for deterministic SQL output

### Retry Prompt
- Includes the failed SQL and the exact error message
- Asks Gemini to specifically fix the issue

### Explanation Prompt
- Converts query results into 2-4 sentence plain English
- Highlights key numbers and findings
- Written for non-technical users

---

## 🗂️ Logging

All logs are stored in `logs/` directory:
- Console: real-time coloured output
- File: `logs/nl2sql_YYYYMMDD.log`

---

## 📦 Key Dependencies

| Package | Purpose |
|---|---|
| `google-generativeai` | Gemini API SDK |
| `langchain-google-genai` | LangChain + Gemini integration |
| `langchain` | LCEL chains, prompt templates |
| `streamlit` | Web UI framework |
| `sqlalchemy` | Database ORM + connection pooling |
| `mysql-connector-python` | MySQL driver |
| `pandas` | Data manipulation + display |
| `python-dotenv` | Environment variable loading |
| `antigravity` | 🪐 Easter egg |

---

## 🐛 Troubleshooting

| Problem | Fix |
|---|---|
| `GEMINI_API_KEY not found` | Check `.env` file exists and has correct key |
| `MySQL connection refused` | Start MySQL: `brew services start mysql` |
| `Access denied for user` | Check `DB_USER` and `DB_PASSWORD` in `.env` |
| `Table doesn't exist` | Run `python setup_db.py` first |
| `Module not found` | Activate venv: `source venv/bin/activate` |
| `Quota exceeded` | Gemini free tier has rate limits; wait 60s and retry |

---

*Built for learning, interviews, and practical NLP + database integration.*
