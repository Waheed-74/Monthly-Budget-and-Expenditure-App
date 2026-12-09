"""
My Household Budget - Personal Monthly Budget, Income and Expense Manager
=========================================================================
Technology: Python, Streamlit, SQLite, Pandas, Plotly, Groq API (optional AI).

Layout of this file
  1. Configuration and constants
  2. Database layer (SQLite), schema, backup and restore
  3. Calculation logic (grocery tax/unit conversion, budgets, bills, comparison)
  4. UI helpers
  5. Pages (Dashboard, Income, Budget, Expenses, Groceries, Bills, Vehicles,
     Reports, AI Assistant, Backup and Data, Settings)
  6. main()
"""
from __future__ import annotations

import calendar
import io
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

st.set_page_config(
    page_title="My Household Budget",
    page_icon="💰",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================================
# 1. CONFIGURATION AND CONSTANTS
# ============================================================================
APP_TITLE = "My Household Budget"
SCHEMA_VERSION = 1
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"  # configurable in Settings or secrets
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

PAYMENT_METHODS = ["Cash", "Debit card", "Credit card", "Bank transfer"]
FREQUENCIES = ["Weekly", "Monthly", "Quarterly", "Annually"]
MONTH_NAMES = list(calendar.month_name)[1:]

GROCERY_CAT = "Groceries and Household Supplies"
UTILITY_CAT = "Utilities and Bills"
VEHICLE_CAT = "Vehicles and Transportation"

DEFAULT_INCOME_CATEGORIES = [
    "Salary", "Pension", "Consultancy", "Teaching and academic assignments",
    "Business income", "Rental income", "Other income",
]

DEFAULT_EXPENSE_STRUCTURE = {
    GROCERY_CAT: [
        "Monthly groceries", "Weekly groceries", "Vegetables", "Fruits",
        "Meat and chicken", "Fish", "Milk and dairy products", "Bakery items",
        "Rice, flour and pulses", "Cooking oil and other kitchen supplies",
        "Cleaning materials", "Toiletries", "Other household items",
    ],
    UTILITY_CAT: [
        "Electricity", "Gas", "Water", "Internet", "Mobile phone bills",
        "Television or other subscriptions",
    ],
    "House and Property": [
        "DHA monthly subscription or maintenance", "Water filter replacement",
        "Water filtration maintenance", "Plumbing", "Electrical repairs",
        "House maintenance", "Other household repairs",
    ],
    "Family and Personal Expenses": [
        "Pocket money for wife", "Pocket money - Child 1", "Pocket money - Child 2",
        "Personal expenses", "Clothing", "Medical and pharmacy",
        "Education and tuition", "Gifts and family functions",
    ],
    VEHICLE_CAT: [
        "Car fuel", "Other vehicle fuel", "Vehicle repair", "Vehicle maintenance",
        "Engine oil and filters", "Tyres and batteries",
        "Vehicle registration and insurance", "Toll taxes", "Parking",
        "Other transportation expenses",
    ],
    "Clubs and Memberships": [
        "Club membership fees", "Monthly club payments", "Restaurants and dining",
        "Sports and recreational activities",
    ],
    "Subscriptions and Digital Services": [
        "Monthly subscriptions", "Annual subscriptions", "Software subscriptions",
        "Online services",
    ],
    "Miscellaneous": [
        "Charity and donations", "Travel", "Entertainment", "Unexpected expenses",
        "Other miscellaneous expenses",
    ],
}

# Grocery product categories double as sub-categories of the grocery expense head.
GROCERY_PRODUCT_CATEGORIES = [
    s for s in DEFAULT_EXPENSE_STRUCTURE[GROCERY_CAT]
    if s not in ("Monthly groceries", "Weekly groceries")
]

DEFAULT_TAXES = [("Exempt / zero-rated", 0.0), ("GST 18%", 18.0)]

# unit -> (family, factor to the base unit of the family: g, ml or piece)
UNIT_INFO = {
    "g": ("weight", 1.0), "kg": ("weight", 1000.0),
    "ml": ("volume", 1.0), "litre": ("volume", 1000.0),
    "piece": ("count", 1.0), "packet": ("count", 1.0), "dozen": ("count", 12.0),
}
UNIT_ALIASES = {
    "kgs": "kg", "kilogram": "kg", "kilograms": "kg", "gram": "g", "grams": "g",
    "gm": "g", "gms": "g", "l": "litre", "ltr": "litre", "liter": "litre",
    "litres": "litre", "liters": "litre", "lt": "litre", "millilitre": "ml",
    "milliliter": "ml", "pcs": "piece", "pc": "piece", "pieces": "piece",
    "packets": "packet", "pack": "packet", "packs": "packet", "dozens": "dozen",
}
FAMILY_LABEL = {"weight": "kg", "volume": "litre", "count": "piece"}
FAMILY_DISPLAY_FACTOR = {"weight": 1000.0, "volume": 1000.0, "count": 1.0}

VEHICLE_EXPENSE_TYPES = {
    "Fuel": None,  # sub-category depends on vehicle kind
    "Repair": "Vehicle repair",
    "Maintenance": "Vehicle maintenance",
    "Oil change": "Engine oil and filters",
    "Tyres": "Tyres and batteries",
    "Battery": "Tyres and batteries",
    "Toll": "Toll taxes",
    "Parking": "Parking",
    "Registration / insurance": "Vehicle registration and insurance",
    "Other": "Other transportation expenses",
}

BACKUP_REQUIRED_TABLES = {
    "settings", "income_categories", "income", "expense_categories", "subcategories",
    "expenses", "budgets", "shops", "taxes", "grocery_products", "grocery_purchases",
    "grocery_price_history", "recurring_bills", "bill_payments", "vehicles",
    "vehicle_expenses",
}

# ============================================================================
# 2. DATABASE LAYER
# ============================================================================
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS income_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS income (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    income_date TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES income_categories(id),
    amount REAL NOT NULL CHECK (amount > 0),
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_income_date ON income(income_date);
CREATE INDEX IF NOT EXISTS idx_income_cat ON income(category_id);

CREATE TABLE IF NOT EXISTS expense_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS subcategories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER NOT NULL REFERENCES expense_categories(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    UNIQUE (category_id, name)
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expense_date TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES expense_categories(id),
    subcategory_id INTEGER REFERENCES subcategories(id),
    amount REAL NOT NULL CHECK (amount > 0),
    payment_method TEXT NOT NULL DEFAULT 'Cash',
    vendor TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    receipt_ref TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    source_id INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_exp_date ON expenses(expense_date);
CREATE INDEX IF NOT EXISTS idx_exp_cat ON expenses(category_id);
CREATE INDEX IF NOT EXISTS idx_exp_source ON expenses(source, source_id);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    budget_year INTEGER NOT NULL,
    budget_month INTEGER NOT NULL CHECK (budget_month BETWEEN 1 AND 12),
    category_id INTEGER NOT NULL REFERENCES expense_categories(id) ON DELETE CASCADE,
    amount REAL NOT NULL CHECK (amount >= 0),
    carry_forward INTEGER NOT NULL DEFAULT 0,
    UNIQUE (budget_year, budget_month, category_id)
);

CREATE TABLE IF NOT EXISTS shops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS taxes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    rate REAL NOT NULL CHECK (rate >= 0 AND rate <= 100),
    is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS grocery_products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE,
    brand TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
    category TEXT NOT NULL DEFAULT 'Other household items',
    preferred_shop_id INTEGER REFERENCES shops(id) ON DELETE SET NULL,
    UNIQUE (name, brand)
);
CREATE TABLE IF NOT EXISTS grocery_purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_date TEXT NOT NULL,
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    product_id INTEGER NOT NULL REFERENCES grocery_products(id),
    pack_qty REAL NOT NULL CHECK (pack_qty > 0),
    pack_unit TEXT NOT NULL,
    family TEXT NOT NULL,
    qty_bought REAL NOT NULL CHECK (qty_bought > 0),
    unit_price REAL NOT NULL CHECK (unit_price >= 0),
    price_includes_tax INTEGER NOT NULL DEFAULT 0,
    tax_rate REAL NOT NULL DEFAULT 0,
    discount REAL NOT NULL DEFAULT 0,
    discount_timing TEXT NOT NULL DEFAULT 'Before tax',
    other_tax REAL NOT NULL DEFAULT 0,
    taxable_amount REAL NOT NULL DEFAULT 0,
    tax_amount REAL NOT NULL DEFAULT 0,
    total_paid REAL NOT NULL,
    base_qty REAL NOT NULL,
    unit_cost REAL NOT NULL,
    expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_gp_date ON grocery_purchases(purchase_date);
CREATE INDEX IF NOT EXISTS idx_gp_shop ON grocery_purchases(shop_id);
CREATE INDEX IF NOT EXISTS idx_gp_product ON grocery_purchases(product_id);

CREATE TABLE IF NOT EXISTS grocery_price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purchase_id INTEGER NOT NULL REFERENCES grocery_purchases(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES grocery_products(id),
    shop_id INTEGER NOT NULL REFERENCES shops(id),
    price_date TEXT NOT NULL,
    family TEXT NOT NULL,
    unit_cost REAL NOT NULL,
    unit_cost_before_tax REAL NOT NULL,
    total_paid REAL NOT NULL,
    base_qty REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gph_lookup ON grocery_price_history(product_id, shop_id, price_date);

CREATE TABLE IF NOT EXISTS recurring_bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES expense_categories(id),
    subcategory_id INTEGER REFERENCES subcategories(id),
    amount REAL NOT NULL DEFAULT 0 CHECK (amount >= 0),
    is_variable INTEGER NOT NULL DEFAULT 0,
    frequency TEXT NOT NULL CHECK (frequency IN ('Weekly','Monthly','Quarterly','Annually')),
    next_due TEXT NOT NULL,
    anchor_day INTEGER NOT NULL DEFAULT 1,
    last_paid_date TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS bill_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_id INTEGER NOT NULL REFERENCES recurring_bills(id) ON DELETE CASCADE,
    due_date TEXT NOT NULL,
    paid_date TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount >= 0),
    expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_bp_paid ON bill_payments(paid_date);

CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    reg_no TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'Car',
    is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS vehicle_expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),
    expense_date TEXT NOT NULL,
    expense_type TEXT NOT NULL,
    amount REAL NOT NULL CHECK (amount > 0),
    fuel_litres REAL,
    fuel_price REAL,
    odometer REAL,
    vendor TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_ve_vehicle ON vehicle_expenses(vehicle_id, expense_date);
"""


def get_db_path() -> Path:
    """Permanent database location.

    Windows : %LOCALAPPDATA%\\PersonalBudgetApp\\budget.db
    Others  : ~/.local/share/PersonalBudgetApp/budget.db
    Override: set the BUDGET_DB_PATH environment variable.
    """
    override = os.environ.get("BUDGET_DB_PATH")
    if override:
        path = Path(override).expanduser()
    else:
        if os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        path = base / "PersonalBudgetApp" / "budget.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def is_cloud() -> bool:
    """Best-effort detection of Streamlit Community Cloud."""
    return Path("/mount/src").exists() or os.environ.get("HOME") == "/home/appuser"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(get_db_path()), timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx():
    """Database transaction: commits on success, rolls back on any error."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query(sql: str, params: tuple = ()) -> pd.DataFrame:
    conn = connect()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def execute(sql: str, params: tuple = ()) -> int:
    with tx() as conn:
        return conn.execute(sql, params).lastrowid


def scalar(sql: str, params: tuple = (), default=0.0):
    df = query(sql, params)
    if df.empty or pd.isna(df.iloc[0, 0]):
        return default
    return df.iloc[0, 0]


def get_setting(key: str, default: str = "") -> str:
    df = query("SELECT value FROM settings WHERE key = ?", (key,))
    return default if df.empty or df.iloc[0, 0] is None else str(df.iloc[0, 0])


def set_setting(key: str, value) -> None:
    execute(
        "INSERT INTO settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def seed_defaults(conn: sqlite3.Connection) -> None:
    """Insert default categories once. Never runs again on an existing database."""
    if conn.execute("SELECT 1 FROM settings WHERE key = 'seed_done'").fetchone():
        return
    for name in DEFAULT_INCOME_CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO income_categories(name) VALUES (?)", (name,))
    for cat, subs in DEFAULT_EXPENSE_STRUCTURE.items():
        conn.execute("INSERT OR IGNORE INTO expense_categories(name) VALUES (?)", (cat,))
        cid = conn.execute("SELECT id FROM expense_categories WHERE name = ?", (cat,)).fetchone()[0]
        for sub in subs:
            conn.execute(
                "INSERT OR IGNORE INTO subcategories(category_id, name) VALUES (?, ?)", (cid, sub)
            )
    for name, rate in DEFAULT_TAXES:
        conn.execute("INSERT OR IGNORE INTO taxes(name, rate) VALUES (?, ?)", (name, rate))
    for key, val in (("opening_balance", "0"), ("reminder_days", "7"),
                     ("schema_version", str(SCHEMA_VERSION)), ("seed_done", "1")):
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, val))


def init_schema() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA_SQL)
        with conn:
            seed_defaults(conn)
    finally:
        conn.close()


@st.cache_resource
def init_db() -> bool:
    init_schema()
    return True


# ---- backup / restore -------------------------------------------------------
def backup_dir() -> Path:
    return get_db_path().parent / "backups"


def make_backup_bytes() -> bytes:
    """Consistent snapshot of the live database (uses SQLite's online backup API)."""
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / "backup.db"
        src = connect()
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return target.read_bytes()


def auto_local_backup() -> None:
    """Keep one automatic snapshot per day (last 15 kept) next to the database."""
    if st.session_state.get("_auto_backup_done"):
        return
    st.session_state["_auto_backup_done"] = True
    try:
        folder = backup_dir()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"auto_{date.today():%Y%m%d}.db"
        if not target.exists():
            target.write_bytes(make_backup_bytes())
        for old in sorted(folder.glob("auto_*.db"))[:-15]:
            old.unlink()
    except Exception:
        pass  # a failed automatic backup must never stop the app


def validate_backup(data: bytes) -> tuple[bool, str]:
    if not data.startswith(b"SQLite format 3\x00"):
        return False, "This file is not a SQLite database."
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "check.db"
        path.write_bytes(data)
        conn = sqlite3.connect(str(path))
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                return False, "The file failed the database integrity check."
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        except sqlite3.DatabaseError as exc:
            return False, f"Not a valid database: {exc}"
        finally:
            conn.close()
    missing = BACKUP_REQUIRED_TABLES - tables
    if missing:
        return False, "This is not a backup of this application. Missing tables: " + ", ".join(sorted(missing))
    return True, "Backup file is valid."


def restore_backup(data: bytes) -> str:
    """Replace the live database with an uploaded backup (after saving a safety copy)."""
    ok, msg = validate_backup(data)
    if not ok:
        raise ValueError(msg)
    folder = backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    safety = folder / f"before_restore_{datetime.now():%Y%m%d_%H%M%S}.db"
    safety.write_bytes(make_backup_bytes())
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "restore.db"
        path.write_bytes(data)
        src = sqlite3.connect(str(path))
        dst = connect()
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
    init_schema()
    return str(safety)


def export_all_csv_zip() -> bytes:
    """Every table as a CSV inside one ZIP (portable, human-readable backup)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for table in sorted(BACKUP_REQUIRED_TABLES):
            zf.writestr(f"{table}.csv", query(f"SELECT * FROM {table}").to_csv(index=False))
    return buf.getvalue()


# ============================================================================
# 3. CALCULATION LOGIC
# ============================================================================
def month_range(y: int, m: int) -> tuple[str, str]:
    last = calendar.monthrange(y, m)[1]
    return date(y, m, 1).isoformat(), date(y, m, last).isoformat()


def year_range(y: int) -> tuple[str, str]:
    return date(y, 1, 1).isoformat(), date(y, 12, 31).isoformat()


def month_list(y: int, m: int, n: int) -> list[tuple[int, int]]:
    """The n months ending with (y, m), oldest first."""
    out = []
    for i in range(n - 1, -1, -1):
        idx = y * 12 + (m - 1) - i
        out.append((idx // 12, idx % 12 + 1))
    return out


def month_label(y: int, m: int) -> str:
    return f"{calendar.month_abbr[m]} {y}"


def add_months(d: date, n: int, anchor: int | None = None) -> date:
    idx = d.year * 12 + (d.month - 1) + n
    y, m = idx // 12, idx % 12 + 1
    day = min(anchor or d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def next_due_date(d: date, frequency: str, anchor: int | None = None) -> date:
    if frequency == "Weekly":
        return d + timedelta(days=7)
    months = {"Monthly": 1, "Quarterly": 3, "Annually": 12}[frequency]
    return add_months(d, months, anchor)


def safe_pct(part: float, whole: float) -> float:
    return 0.0 if not whole else part / whole * 100.0


def normalise_unit(unit: str) -> str | None:
    u = str(unit).strip().lower()
    u = UNIT_ALIASES.get(u, u)
    return u if u in UNIT_INFO else None


def calc_grocery_line(
    unit_price: float, qty: float, pack_qty: float, pack_unit: str,
    includes_tax: bool, tax_rate: float, discount: float = 0.0,
    discount_timing: str = "Before tax", other_tax: float = 0.0,
    total_override: float = 0.0,
) -> dict:
    """Final payable amount and comparable unit cost of one grocery line.

    unit_price         price of ONE pack as shown on the shelf/receipt
    includes_tax       True: shelf price already contains sales tax/GST
    discount           total discount in Rs for the whole line
    discount_timing    'Before tax': tax is charged on the discounted price
                       'After tax' : tax is charged on the full price and the
                                     discount is deducted from the final bill
    other_tax          other taxes/charges in Rs (added to the bill, counted as tax)
    total_override     if > 0, the actual amount printed on the receipt
    Returns taxable amount, GST amount, total paid, base quantity (g/ml/piece)
    and the unit cost per kg / litre / piece.
    """
    unit = normalise_unit(pack_unit)
    if unit is None:
        raise ValueError(f"Unknown unit '{pack_unit}'.")
    if pack_qty <= 0 or qty <= 0:
        raise ValueError("Pack size and quantity must be greater than zero.")
    if unit_price < 0 or discount < 0 or other_tax < 0 or total_override < 0:
        raise ValueError("Prices, discounts and taxes cannot be negative.")
    if not 0 <= tax_rate <= 100:
        raise ValueError("Tax rate must be between 0 and 100.")
    r = tax_rate / 100.0
    gross = unit_price * qty
    before = discount_timing == "Before tax"
    if includes_tax:
        if before:
            goods_total = gross - discount
            taxable = goods_total / (1 + r)
        else:
            taxable = gross / (1 + r)
            goods_total = gross - discount
        gst = taxable * r
    else:
        if before:
            taxable = gross - discount
            gst = taxable * r
            goods_total = taxable + gst
        else:
            taxable = gross
            gst = taxable * r
            goods_total = gross + gst - discount
    if goods_total < -1e-9 or taxable < -1e-9:
        raise ValueError("The discount is larger than the amount payable.")
    goods_total, taxable, gst = max(goods_total, 0.0), max(taxable, 0.0), max(gst, 0.0)
    total = goods_total + other_tax
    if total_override > 0:
        total = total_override
    family, factor = UNIT_INFO[unit]
    base_qty = pack_qty * factor * qty
    disp_qty = base_qty / FAMILY_DISPLAY_FACTOR[family]
    return {
        "unit": unit, "family": family, "gross": round(gross, 2),
        "taxable": round(taxable, 2), "gst": round(gst, 2),
        "other_tax": round(other_tax, 2), "total": round(total, 2),
        "base_qty": base_qty, "display_qty": disp_qty,
        "unit_cost": round(total / disp_qty, 4),
        "unit_cost_before_tax": round(taxable / disp_qty, 4),
    }


def get_or_create_shop(conn: sqlite3.Connection, name: str) -> int:
    row = conn.execute("SELECT id FROM shops WHERE name = ?", (name.strip(),)).fetchone()
    if row:
        return row[0]
    return conn.execute("INSERT INTO shops(name) VALUES (?)", (name.strip(),)).lastrowid


def get_or_create_product(conn: sqlite3.Connection, name: str, brand: str, category: str) -> int:
    row = conn.execute(
        "SELECT id FROM grocery_products WHERE name = ? AND brand = ?", (name.strip(), brand.strip())
    ).fetchone()
    if row:
        return row[0]
    return conn.execute(
        "INSERT INTO grocery_products(name, brand, category) VALUES (?, ?, ?)",
        (name.strip(), brand.strip(), category),
    ).lastrowid


def get_or_create_category(conn: sqlite3.Connection, table: str, name: str) -> int:
    assert table in ("income_categories", "expense_categories")
    row = conn.execute(f"SELECT id FROM {table} WHERE name = ?", (name.strip(),)).fetchone()
    if row:
        return row[0]
    return conn.execute(f"INSERT INTO {table}(name) VALUES (?)", (name.strip(),)).lastrowid


def get_or_create_subcategory(conn: sqlite3.Connection, cat_id: int, name: str) -> int:
    row = conn.execute(
        "SELECT id FROM subcategories WHERE category_id = ? AND name = ?", (cat_id, name.strip())
    ).fetchone()
    if row:
        return row[0]
    return conn.execute(
        "INSERT INTO subcategories(category_id, name) VALUES (?, ?)", (cat_id, name.strip())
    ).lastrowid


def save_grocery_purchase(conn: sqlite3.Connection, rec: dict) -> int:
    """Insert a purchase, its price-history row and the linked expense (one transaction)."""
    calc = calc_grocery_line(
        rec["unit_price"], rec["qty"], rec["pack_qty"], rec["pack_unit"],
        rec["includes_tax"], rec["tax_rate"], rec.get("discount", 0.0),
        rec.get("discount_timing", "Before tax"), rec.get("other_tax", 0.0),
        rec.get("total_override", 0.0),
    )
    shop_id = get_or_create_shop(conn, rec["shop"])
    prod_id = get_or_create_product(conn, rec["product"], rec.get("brand", ""), rec.get("category", "Other household items"))
    cur = conn.execute(
        """INSERT INTO grocery_purchases
           (purchase_date, shop_id, product_id, pack_qty, pack_unit, family, qty_bought,
            unit_price, price_includes_tax, tax_rate, discount, discount_timing, other_tax,
            taxable_amount, tax_amount, total_paid, base_qty, unit_cost)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (rec["date"], shop_id, prod_id, rec["pack_qty"], calc["unit"], calc["family"], rec["qty"],
         rec["unit_price"], int(rec["includes_tax"]), rec["tax_rate"], rec.get("discount", 0.0),
         rec.get("discount_timing", "Before tax"), rec.get("other_tax", 0.0), calc["taxable"],
         calc["gst"], calc["total"], calc["base_qty"], calc["unit_cost"]),
    )
    purchase_id = cur.lastrowid
    conn.execute(
        """INSERT INTO grocery_price_history
           (purchase_id, product_id, shop_id, price_date, family, unit_cost,
            unit_cost_before_tax, total_paid, base_qty) VALUES (?,?,?,?,?,?,?,?,?)""",
        (purchase_id, prod_id, shop_id, rec["date"], calc["family"], calc["unit_cost"],
         calc["unit_cost_before_tax"], calc["total"], calc["base_qty"]),
    )
    cat_id = get_or_create_category(conn, "expense_categories", GROCERY_CAT)
    sub = conn.execute(
        "SELECT id FROM subcategories WHERE category_id = ? AND name = ?",
        (cat_id, rec.get("category", "Other household items")),
    ).fetchone()
    desc = f"{rec['product']} x{rec['qty']:g} ({rec['pack_qty']:g} {calc['unit']})"
    exp_id = conn.execute(
        """INSERT INTO expenses(expense_date, category_id, subcategory_id, amount, payment_method,
           vendor, description, source, source_id) VALUES (?,?,?,?,?,?,?,?,?)""",
        (rec["date"], cat_id, sub[0] if sub else None, calc["total"],
         rec.get("payment_method", "Cash"), rec["shop"].strip(), desc, "grocery", purchase_id),
    ).lastrowid
    conn.execute("UPDATE grocery_purchases SET expense_id = ? WHERE id = ?", (exp_id, purchase_id))
    return purchase_id


def delete_grocery_purchases(ids: list[int]) -> None:
    with tx() as conn:
        for pid in ids:
            row = conn.execute("SELECT expense_id FROM grocery_purchases WHERE id = ?", (pid,)).fetchone()
            conn.execute("DELETE FROM grocery_purchases WHERE id = ?", (pid,))  # cascades history
            if row and row[0]:
                conn.execute("DELETE FROM expenses WHERE id = ?", (row[0],))


def effective_budgets(y: int, m: int, lookback: int = 12) -> pd.DataFrame:
    """Budget vs actual per category for one month, including optional carry-forward.

    Carry-forward: if the 'carry forward' box is ticked for a category in a month,
    the unspent part of the previous month's allocation is added to this month.
    """
    months = month_list(y, m, lookback + 1)
    first_key = months[0][0] * 100 + months[0][1]
    cats = query("SELECT id, name FROM expense_categories ORDER BY name")
    b = query(
        "SELECT budget_year, budget_month, category_id, amount, carry_forward FROM budgets "
        "WHERE budget_year * 100 + budget_month BETWEEN ? AND ?", (first_key, y * 100 + m))
    start, end = month_range(*months[0])[0], month_range(y, m)[1]
    a = query(
        "SELECT substr(expense_date, 1, 7) AS ym, category_id, SUM(amount) AS amount FROM expenses "
        "WHERE expense_date BETWEEN ? AND ? GROUP BY ym, category_id", (start, end))
    budget_rows = {(int(r.budget_year), int(r.budget_month), int(r.category_id)): (float(r.amount), int(r.carry_forward))
                   for r in b.itertuples()}
    actual = {(r.ym, int(r.category_id)): float(r.amount) for r in a.itertuples()}
    carry_in: dict[int, float] = {}
    out = []
    for yy, mm in months:
        ym = f"{yy:04d}-{mm:02d}"
        new_carry: dict[int, float] = {}
        for cid, cname in zip(cats["id"], cats["name"]):
            cid = int(cid)
            act = actual.get((ym, cid), 0.0)
            row = budget_rows.get((yy, mm, cid))
            if row is None:
                base, flag, cin, alloc = 0.0, 0, 0.0, 0.0
                new_carry[cid] = 0.0
            else:
                base, flag = row
                cin = carry_in.get(cid, 0.0) if flag else 0.0
                alloc = base + cin
                new_carry[cid] = max(alloc - act, 0.0)
            if (yy, mm) == (y, m) and (alloc > 0 or act > 0 or base > 0 or flag):
                used = safe_pct(act, alloc)
                if alloc <= 0:
                    status = "No budget set"
                elif act > alloc + 1e-9:
                    status = "Exceeded"
                elif used >= 80:
                    status = "Warning (80%+)"
                else:
                    status = "On track"
                out.append({
                    "category_id": cid, "Category": cname, "Budget": base,
                    "Carry-forward": cin, "Allocation": alloc, "Actual": act,
                    "Remaining": alloc - act, "Used %": used, "Status": status,
                    "carry_flag": bool(flag),
                })
        carry_in = new_carry
    cols = ["category_id", "Category", "Budget", "Carry-forward", "Allocation", "Actual",
            "Remaining", "Used %", "Status", "carry_flag"]
    return pd.DataFrame(out, columns=cols)


def month_summary(y: int, m: int) -> dict:
    s, e = month_range(y, m)
    income = float(scalar("SELECT COALESCE(SUM(amount),0) FROM income WHERE income_date BETWEEN ? AND ?", (s, e)))
    expense = float(scalar("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE expense_date BETWEEN ? AND ?", (s, e)))
    cats = query(
        "SELECT c.name, SUM(e.amount) AS amount FROM expenses e JOIN expense_categories c ON c.id = e.category_id "
        "WHERE e.expense_date BETWEEN ? AND ? GROUP BY c.name", (s, e))
    by_cat = dict(zip(cats["name"], cats["amount"].astype(float)))
    grocery, utility = by_cat.get(GROCERY_CAT, 0.0), by_cat.get(UTILITY_CAT, 0.0)
    try:
        opening = float(get_setting("opening_balance", "0") or 0)
    except ValueError:
        opening = 0.0
    cum_inc = float(scalar("SELECT COALESCE(SUM(amount),0) FROM income WHERE income_date <= ?", (e,)))
    cum_exp = float(scalar("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE expense_date <= ?", (e,)))
    eb = effective_budgets(y, m)
    budget = float(eb["Allocation"].sum()) if not eb.empty else 0.0
    return {
        "income": income, "expense": expense, "savings": income - expense,
        "savings_rate": safe_pct(income - expense, income), "budget": budget,
        "utilisation": safe_pct(expense, budget), "grocery": grocery, "utility": utility,
        "other": expense - grocery - utility, "remaining": opening + cum_inc - cum_exp,
        "by_cat": by_cat, "budget_df": eb,
    }


def monthly_trend(y: int, m: int, n: int = 6) -> pd.DataFrame:
    months = month_list(y, m, n)
    start, end = month_range(*months[0])[0], month_range(y, m)[1]
    inc = query("SELECT substr(income_date,1,7) AS ym, SUM(amount) AS v FROM income "
                "WHERE income_date BETWEEN ? AND ? GROUP BY ym", (start, end))
    exp = query("SELECT substr(expense_date,1,7) AS ym, SUM(amount) AS v FROM expenses "
                "WHERE expense_date BETWEEN ? AND ? GROUP BY ym", (start, end))
    gro = query("SELECT substr(e.expense_date,1,7) AS ym, SUM(e.amount) AS v FROM expenses e "
                "JOIN expense_categories c ON c.id = e.category_id "
                "WHERE c.name = ? AND e.expense_date BETWEEN ? AND ? GROUP BY ym", (GROCERY_CAT, start, end))
    i, x, g = (dict(zip(d["ym"], d["v"])) for d in (inc, exp, gro))
    rows = []
    for yy, mm in months:
        ym = f"{yy:04d}-{mm:02d}"
        rows.append({"Month": month_label(yy, mm), "Income": float(i.get(ym, 0)),
                     "Expenditure": float(x.get(ym, 0)), "Grocery": float(g.get(ym, 0))})
    df = pd.DataFrame(rows)
    df["Savings"] = df["Income"] - df["Expenditure"]
    return df


# ---- bills -----------------------------------------------------------------
def bills_df(active_only: bool = True) -> pd.DataFrame:
    sql = ("SELECT b.id, b.name, c.name AS category, b.amount, b.is_variable, b.frequency, "
           "b.next_due, b.last_paid_date, b.is_active, b.notes, b.category_id, b.subcategory_id, b.anchor_day "
           "FROM recurring_bills b JOIN expense_categories c ON c.id = b.category_id")
    if active_only:
        sql += " WHERE b.is_active = 1"
    df = query(sql + " ORDER BY b.next_due, b.name")
    if df.empty:
        df["days_left"], df["status"] = pd.Series(dtype=int), pd.Series(dtype=str)
        return df
    try:
        reminder = int(get_setting("reminder_days", "7") or 7)
    except ValueError:
        reminder = 7
    today = date.today()
    df["days_left"] = [(date.fromisoformat(d) - today).days for d in df["next_due"]]

    def label(n: int) -> str:
        if n < 0:
            return f"Overdue by {-n} day{'s' if n != -1 else ''}"
        if n == 0:
            return "Due today"
        if n <= reminder:
            return f"Due in {n} day{'s' if n != 1 else ''}"
        return "Upcoming"

    df["status"] = df["days_left"].map(label)
    return df


def mark_bill_paid(bill_id: int, paid_on: date, amount: float, method: str, record_expense: bool) -> None:
    with tx() as conn:
        b = conn.execute(
            "SELECT name, category_id, subcategory_id, frequency, next_due, anchor_day "
            "FROM recurring_bills WHERE id = ?", (bill_id,)).fetchone()
        if not b:
            raise ValueError("Bill not found.")
        name, cat_id, sub_id, freq, due, anchor = b
        exp_id = None
        if record_expense and amount > 0:
            exp_id = conn.execute(
                """INSERT INTO expenses(expense_date, category_id, subcategory_id, amount, payment_method,
                   vendor, description, source) VALUES (?,?,?,?,?,?,?, 'bill')""",
                (paid_on.isoformat(), cat_id, sub_id, amount, method, name, f"{name} - due {fmt_date(due)}"),
            ).lastrowid
        conn.execute("INSERT INTO bill_payments(bill_id, due_date, paid_date, amount, expense_id) VALUES (?,?,?,?,?)",
                     (bill_id, due, paid_on.isoformat(), amount, exp_id))
        nxt = next_due_date(date.fromisoformat(due), freq, anchor)
        conn.execute("UPDATE recurring_bills SET next_due = ?, last_paid_date = ? WHERE id = ?",
                     (nxt.isoformat(), paid_on.isoformat(), bill_id))


# ---- grocery comparison ----------------------------------------------------
BASIS_COLUMN = {"Latest price": "latest", "Average price": "average", "Lowest recorded price": "lowest"}


def price_history(since: str | None = None, until: str | None = None) -> pd.DataFrame:
    sql = """SELECT h.id, h.purchase_id, h.product_id, h.shop_id, h.price_date, h.family, h.unit_cost,
                    h.unit_cost_before_tax, h.total_paid, h.base_qty, p.name AS product, p.brand,
                    p.category, s.name AS shop, g.tax_amount + g.other_tax AS tax_total
             FROM grocery_price_history h
             JOIN grocery_products p ON p.id = h.product_id
             JOIN shops s ON s.id = h.shop_id
             JOIN grocery_purchases g ON g.id = h.purchase_id
             WHERE 1 = 1"""
    params: list = []
    if since:
        sql += " AND h.price_date >= ?"
        params.append(since)
    if until:
        sql += " AND h.price_date <= ?"
        params.append(until)
    df = query(sql + " ORDER BY h.price_date, h.id", tuple(params))
    if not df.empty:
        df["item"] = [n if not b else f"{n} ({b})" for n, b in zip(df["product"], df["brand"])]
    return df


def build_comparison(basis: str = "Latest price", since: str | None = None):
    """Compare unit costs (final payable price per kg / litre / piece) across shops.

    Returns (wide comparison table, long table with one row per product+shop, shop price index).
    """
    h = price_history(since)
    empty = pd.DataFrame()
    if h.empty:
        return empty, empty, empty
    col = BASIS_COLUMN[basis]
    long = (h.groupby(["product_id", "item", "family", "shop"], as_index=False)
            .agg(latest=("unit_cost", "last"), average=("unit_cost", "mean"),
                 lowest=("unit_cost", "min"), purchases=("unit_cost", "size"),
                 last_date=("price_date", "max")))
    long["price"] = long[col]
    wide = long.pivot_table(index=["product_id", "item", "family"], columns="shop", values="price")
    shop_cols = list(wide.columns)
    vals = wide[shop_cols]
    comp = wide.reset_index()
    comp["Shops compared"] = vals.notna().sum(axis=1).values
    comp["Cheapest shop"] = vals.idxmin(axis=1).values
    comp["Cheapest price"] = vals.min(axis=1).values
    comp["Highest price"] = vals.max(axis=1).values
    comp["Difference"] = comp["Highest price"] - comp["Cheapest price"]
    comp["Difference %"] = [safe_pct(d, c) for d, c in zip(comp["Difference"], comp["Cheapest price"])]
    comp.loc[comp["Shops compared"] < 2, ["Difference", "Difference %"]] = float("nan")
    comp["Per"] = comp["family"].map(FAMILY_LABEL)
    # shop price index: average of (shop price / cheapest price) over products sold in 2+ shops
    multi = comp[comp["Shops compared"] >= 2][["product_id", "family", "Cheapest price"]]
    idx = long.merge(multi, on=["product_id", "family"])
    idx = idx[idx["Cheapest price"] > 0]
    if idx.empty:
        index_df = empty
    else:
        idx["ratio"] = idx["price"] / idx["Cheapest price"]
        index_df = (idx.groupby("shop", as_index=False)
                    .agg(**{"Products compared": ("ratio", "size"), "Price index": ("ratio", "mean")}))
        wins = comp[comp["Shops compared"] >= 2]["Cheapest shop"].value_counts()
        index_df["Times cheapest"] = index_df["shop"].map(wins).fillna(0).astype(int)
        index_df["Price index"] = index_df["Price index"] * 100
        index_df = index_df.sort_values("Price index").rename(columns={"shop": "Shop"})
    return comp, long, index_df


def potential_savings(comp: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    """What the purchases in the period would have cost at each product's cheapest shop."""
    h = price_history(start, end)
    if h.empty or comp.empty:
        return pd.DataFrame()
    cheap = comp[comp["Shops compared"] >= 2][["product_id", "family", "Cheapest price", "Cheapest shop"]]
    d = h.merge(cheap, on=["product_id", "family"])
    if d.empty:
        return pd.DataFrame()
    d["disp_qty"] = d["base_qty"] / d["family"].map(FAMILY_DISPLAY_FACTOR)
    d["cost_at_cheapest"] = d["disp_qty"] * d["Cheapest price"]
    d["Saving"] = (d["total_paid"] - d["cost_at_cheapest"]).clip(lower=0)
    out = (d.groupby(["item", "shop", "Cheapest shop"], as_index=False)
           .agg(**{"Paid": ("total_paid", "sum"), "Cost at cheapest shop": ("cost_at_cheapest", "sum"),
                   "Potential saving": ("Saving", "sum")}))
    out = out.rename(columns={"item": "Product", "shop": "Bought at"})
    return out.sort_values("Potential saving", ascending=False)


# ============================================================================
# 4. UI HELPERS
# ============================================================================
CSS = """
<style>
html { font-size: 17px; }
.block-container { padding-top: 2rem; max-width: 1400px; }
h1 { font-size: 2.1rem !important; }
h2, h3 { font-weight: 650 !important; }
.stButton > button, .stDownloadButton > button {
    min-height: 3rem; font-size: 1.05rem; font-weight: 600; border-radius: 10px; padding: 0.4rem 1.2rem;
}
[data-testid="stMetricValue"] { font-size: 1.9rem; font-weight: 700; }
[data-testid="stMetricLabel"] p { font-size: 1.0rem; }
[data-testid="stSidebar"] [role="radiogroup"] label { padding: 0.35rem 0; font-size: 1.05rem; }
.stTabs [data-baseweb="tab"] { font-size: 1.05rem; padding: 0.7rem 1.1rem; }
input, textarea, [data-baseweb="select"] { font-size: 1.02rem !important; }
</style>
"""


def money(x) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        v = 0.0
    if pd.isna(v):
        return "–"
    return f"{'-' if v < 0 else ''}Rs {abs(v):,.2f}"


def fmt_date(iso) -> str:
    try:
        return datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%d-%m-%Y")
    except ValueError:
        return str(iso)


def S(fn, *args, **kwargs):
    """Call a Streamlit widget so that it stretches to the container width on any 1.x version."""
    try:
        return fn(*args, width="stretch", **kwargs)
    except Exception:
        return fn(*args, use_container_width=True, **kwargs)


def flash(kind: str, msg: str) -> None:
    st.session_state.setdefault("_flash", []).append((kind, msg))


def show_flash() -> None:
    show = {"success": st.success, "error": st.error, "warning": st.warning, "info": st.info}
    for kind, msg in st.session_state.pop("_flash", []):
        show[kind](msg, icon={"success": "✅", "error": "⛔", "warning": "⚠️", "info": "ℹ️"}[kind])


def k(name: str) -> str:
    """Widget key that changes when forms are reset (clears the inputs)."""
    return f"{name}_{st.session_state.get('_ver', 0)}"


def reset_forms() -> None:
    st.session_state["_ver"] = st.session_state.get("_ver", 0) + 1


def done(name: str, message: str) -> None:
    """Standard end of a successful save: message, clear the form, refresh the page."""
    st.session_state.pop(f"_dupflag_{name}", None)
    flash("success", message)
    reset_forms()
    st.rerun()


def dup_checkbox(name: str) -> bool:
    if st.session_state.get(f"_dupflag_{name}"):
        return st.checkbox("Save anyway - I know this may be a duplicate", key=k(f"{name}_dupok"))
    return False


def dup_gate(name: str, is_duplicate: bool, allow: bool) -> bool:
    """True when saving may proceed. Otherwise asks the user to confirm a possible duplicate."""
    if not is_duplicate or allow:
        return True
    st.session_state[f"_dupflag_{name}"] = True
    flash("warning", "A very similar record already exists (same date, amount and details). "
                     "If it is a genuine second entry, tick 'Save anyway' and press Save again.")
    st.rerun()
    return False


def show_table(df: pd.DataFrame, money_cols=(), date_cols=(), pct_cols=(), num_cols=(),
               height: int | None = None, empty_msg: str = "Nothing to show yet.") -> None:
    """Sortable, searchable table with Pakistani formatting (1,234,567.00 and DD-MM-YYYY)."""
    if df is None or df.empty:
        st.info(empty_msg)
        return
    d = df.copy()
    fmt: dict = {c: "{:,.2f}" for c in list(money_cols) + list(num_cols) if c in d.columns}
    fmt.update({c: "{:,.1f}%" for c in pct_cols if c in d.columns})
    for c in date_cols:
        if c in d.columns:
            d[c] = pd.to_datetime(d[c], errors="coerce")
            fmt[c] = lambda v: "" if pd.isna(v) else v.strftime("%d-%m-%Y")
    kwargs = {"hide_index": True}
    if height:
        kwargs["height"] = height
    S(st.dataframe, d.style.format(fmt, na_rep="–"), **kwargs)


def csv_download(df: pd.DataFrame, filename: str, label: str = "⬇️ Download as CSV", date_cols=()) -> None:
    if df is None or df.empty:
        return
    d = df.copy()
    for c in date_cols:
        if c in d.columns:
            d[c] = [fmt_date(v) if pd.notna(v) else "" for v in d[c]]
    S(st.download_button, label, data=d.to_csv(index=False).encode("utf-8-sig"),
      file_name=filename, mime="text/csv", key=f"dl_{filename}")


def style_fig(fig: go.Figure, height: int = 340) -> go.Figure:
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=50, b=10), font=dict(size=14),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""))
    fig.update_yaxes(tickformat=",")
    return fig


def show_fig(fig: go.Figure, key: str) -> None:
    S(st.plotly_chart, style_fig(fig), key=key)


def period_choice(key: str) -> str:
    return st.radio("Show", ["Selected month", "Selected year", "All time"], horizontal=True, key=key)


def period_bounds(choice: str, y: int, m: int) -> tuple[str, str]:
    if choice == "Selected month":
        return month_range(y, m)
    if choice == "Selected year":
        return year_range(y)
    return "0000-01-01", "9999-12-31"


def income_categories() -> pd.DataFrame:
    return query("SELECT id, name FROM income_categories ORDER BY name")


def expense_categories() -> pd.DataFrame:
    return query("SELECT id, name FROM expense_categories ORDER BY name")


def subcategories(cat_id: int | None = None) -> pd.DataFrame:
    if cat_id is None:
        return query("SELECT s.id, s.category_id, s.name, c.name AS category FROM subcategories s "
                     "JOIN expense_categories c ON c.id = s.category_id ORDER BY c.name, s.name")
    return query("SELECT id, category_id, name FROM subcategories WHERE category_id = ? ORDER BY name", (cat_id,))


def shops_df() -> pd.DataFrame:
    return query("SELECT id, name FROM shops ORDER BY name")


def pick(df: pd.DataFrame, label: str, key: str, default_name: str | None = None) -> tuple[int | None, str | None]:
    """Selectbox over a DataFrame with id/name columns. Returns (id, name)."""
    if df.empty:
        st.warning(f"No {label.lower()} available.")
        return None, None
    names = df["name"].tolist()
    idx = names.index(default_name) if default_name in names else 0
    name = st.selectbox(label, names, index=idx, key=key)
    return int(df.loc[df["name"] == name, "id"].iloc[0]), name


def valid_text(value: str, label: str, max_len: int = 200) -> str | None:
    v = (value or "").strip()
    if not v:
        return f"{label} cannot be empty."
    if len(v) > max_len:
        return f"{label} is too long (maximum {max_len} characters)."
    return None


# ============================================================================
# 5. PAGES
# ============================================================================
# ---- Dashboard ---------------------------------------------------------------
def bill_banner() -> None:
    df = bills_df()
    if df.empty:
        return
    overdue = df[df["days_left"] < 0]
    soon = df[(df["days_left"] >= 0) & (df["status"] != "Upcoming")]
    if not overdue.empty:
        names = ", ".join(overdue["name"].head(4))
        st.error(f"**{len(overdue)} bill(s) overdue:** {names}. Open *Bills* to review.", icon="🔔")
    if not soon.empty:
        names = ", ".join(soon["name"].head(4))
        st.warning(f"**{len(soon)} bill(s) due soon:** {names}.", icon="⏰")


def page_dashboard(y: int, m: int) -> None:
    st.title("Dashboard")
    st.caption(f"{MONTH_NAMES[m - 1]} {y}  •  change the month in the sidebar")
    bill_banner()
    s = month_summary(y, m)

    c1, c2, c3, c4 = st.columns(4)
    with c1, st.container(border=True):
        st.metric("Income", money(s["income"]))
    with c2, st.container(border=True):
        st.metric("Expenditure", money(s["expense"]))
    with c3, st.container(border=True):
        st.metric("Remaining balance", money(s["remaining"]),
                  help="Opening balance (Settings) + all income − all expenditure up to the end of this month.")
    with c4, st.container(border=True):
        st.metric("Savings this month", money(s["savings"]),
                  delta=f"{s['savings_rate']:.1f}% of income" if s["income"] else None)

    trend = monthly_trend(y, m, 6)
    left, right = st.columns(2)
    with left:
        fig = go.Figure()
        fig.add_bar(x=trend["Month"], y=trend["Income"], name="Income", marker_color="#2E9E6B")
        fig.add_bar(x=trend["Month"], y=trend["Expenditure"], name="Expenditure", marker_color="#E4572E")
        fig.update_layout(barmode="group", title="Income vs expenditure (6 months)")
        show_fig(fig, "dash_inc_exp")
    with right:
        cat = pd.DataFrame({"Category": list(s["by_cat"].keys()), "Amount": list(s["by_cat"].values())})
        if cat.empty:
            st.info("No expenses recorded this month yet.")
        else:
            cat = cat.sort_values("Amount")
            fig = px.bar(cat, x="Amount", y="Category", orientation="h", title="Where the money went",
                         color_discrete_sequence=["#2D7FF9"])
            show_fig(fig, "dash_cat")

    bd = s["budget_df"]
    if not bd.empty and bd["Allocation"].sum() > 0:
        fig = go.Figure()
        fig.add_bar(x=bd["Category"], y=bd["Allocation"], name="Budget", marker_color="#9AA5B1")
        fig.add_bar(x=bd["Category"], y=bd["Actual"], name="Actual", marker_color="#2D7FF9")
        fig.update_layout(barmode="group", title="Budget vs actual")
        show_fig(fig, "dash_budget")
    else:
        st.info("Set a monthly budget in the *Budget* section to see budget vs actual here.")

    with st.expander("More details: budget, bills, trends and comparison with earlier months"):
        d1, d2, d3, d4, d5 = st.columns(5)
        d1.metric("Total budget", money(s["budget"]))
        d2.metric("Budget used", f"{s['utilisation']:.1f}%")
        d3.metric("Groceries", money(s["grocery"]))
        d4.metric("Utilities", money(s["utility"]))
        d5.metric("Other household", money(s["other"]))

        st.subheader("Outstanding and upcoming bills")
        bills = bills_df()
        if bills.empty:
            st.caption("No recurring bills defined yet.")
        else:
            show_table(bills[["name", "amount", "frequency", "next_due", "status"]].rename(
                columns={"name": "Bill", "amount": "Expected amount", "frequency": "Frequency",
                         "next_due": "Due date", "status": "Status"}),
                money_cols=["Expected amount"], date_cols=["Due date"])

        wide = monthly_trend(y, m, 12)
        a, b = st.columns(2)
        with a:
            fig = px.bar(wide, x="Month", y="Savings", title="Monthly savings trend (12 months)",
                         color=wide["Savings"] >= 0, color_discrete_map={True: "#2E9E6B", False: "#E4572E"})
            fig.update_layout(showlegend=False)
            show_fig(fig, "dash_sav")
        with b:
            fig = px.line(wide, x="Month", y="Grocery", markers=True, title="Grocery expenditure trend (12 months)")
            show_fig(fig, "dash_groc")

        st.subheader("Comparison with previous months")
        comp = monthly_trend(y, m, 7)
        comp["Expenditure change"] = comp["Expenditure"].diff()
        comp["Change %"] = [safe_pct(d, p) if pd.notna(d) else float("nan")
                            for d, p in zip(comp["Expenditure change"], comp["Expenditure"].shift(1))]
        show_table(comp.iloc[1:].iloc[::-1], money_cols=["Income", "Expenditure", "Grocery", "Savings", "Expenditure change"],
                   pct_cols=["Change %"])


# ---- Income -------------------------------------------------------------------
def page_income(y: int, m: int) -> None:
    st.title("Income")
    tab_add, tab_rec, tab_sum = st.tabs(["➕ Add income", "📋 Records (edit / delete)", "📊 Summary"])
    cats = income_categories()

    with tab_add:
        c1, c2 = st.columns(2)
        d = c1.date_input("Date received", value=date.today(), format="DD-MM-YYYY", key=k("inc_date"))
        cid, cname = pick(cats, "Income category / source", k("inc_cat"))
        amt = c2.number_input("Amount received (Rs)", min_value=0.0, step=1000.0, format="%.2f", key=k("inc_amt"))
        desc = st.text_input("Description / remarks (optional)", key=k("inc_desc"), max_chars=200)
        allow = dup_checkbox("income")
        if S(st.button, "💾 Save income", type="primary", key=k("inc_save")):
            if amt <= 0:
                st.error("Please enter an amount greater than zero.")
            elif cid is None:
                st.error("Please choose an income category.")
            else:
                dup = scalar("SELECT COUNT(*) FROM income WHERE income_date=? AND category_id=? "
                             "AND ABS(amount-?)<0.005 AND description=?", (d.isoformat(), cid, amt, desc.strip())) > 0
                if dup_gate("income", dup, allow):
                    execute("INSERT INTO income(income_date, category_id, amount, description) VALUES (?,?,?,?)",
                            (d.isoformat(), cid, amt, desc.strip()))
                    done("income", f"Income of {money(amt)} from {cname} saved.")
        with st.expander("Add a custom income source"):
            new = st.text_input("New income source name", key=k("inc_newcat"), max_chars=60)
            if S(st.button, "Add income source", key=k("inc_newcat_btn")):
                err = valid_text(new, "Name", 60)
                if err:
                    st.error(err)
                elif new.strip().lower() in [n.lower() for n in cats["name"]]:
                    st.error("That income source already exists.")
                else:
                    execute("INSERT INTO income_categories(name) VALUES (?)", (new.strip(),))
                    done("income_cat", f"Income source '{new.strip()}' added.")

    with tab_rec:
        choice = period_choice("inc_period")
        start, end = period_bounds(choice, y, m)
        df = query("SELECT i.id, i.income_date AS Date, c.name AS Category, i.amount AS Amount, "
                   "i.description AS Description FROM income i JOIN income_categories c ON c.id = i.category_id "
                   "WHERE i.income_date BETWEEN ? AND ? ORDER BY i.income_date DESC, i.id DESC", (start, end))
        f1, f2 = st.columns(2)
        sel_cats = f1.multiselect("Filter by category", cats["name"].tolist(), key="inc_f_cat")
        text = f2.text_input("Search description", key="inc_f_text")
        if sel_cats:
            df = df[df["Category"].isin(sel_cats)]
        if text:
            df = df[df["Description"].str.contains(text, case=False, na=False)]
        st.metric("Total income shown", money(df["Amount"].sum() if not df.empty else 0))
        show_table(df.drop(columns="id"), money_cols=["Amount"], date_cols=["Date"], empty_msg="No income records for this selection.")
        csv_download(df.drop(columns="id"), f"income_{choice.replace(' ', '_').lower()}.csv", date_cols=["Date"])

        if not df.empty:
            st.divider()
            st.subheader("Edit or delete a record")
            labels = {int(r.id): f"{fmt_date(r.Date)} | {r.Category} | {money(r.Amount)} | {str(r.Description)[:30]}"
                      for r in df.itertuples()}
            rid = st.selectbox("Choose a record", list(labels), format_func=labels.get, index=None,
                               placeholder="Select a record...", key="inc_edit_pick")
            if rid is not None:
                row = df[df["id"] == rid].iloc[0]
                e1, e2 = st.columns(2)
                ed = e1.date_input("Date", value=date.fromisoformat(row["Date"]), format="DD-MM-YYYY", key=f"ie_d_{rid}")
                names = cats["name"].tolist()
                ecat = e2.selectbox("Category", names, index=names.index(row["Category"]), key=f"ie_c_{rid}")
                eamt = e1.number_input("Amount (Rs)", min_value=0.0, value=float(row["Amount"]), step=1000.0,
                                       format="%.2f", key=f"ie_a_{rid}")
                edesc = e2.text_input("Description", value=row["Description"], key=f"ie_t_{rid}", max_chars=200)
                b1, b2 = st.columns(2)
                if b1.button("💾 Save changes", type="primary", key=f"ie_s_{rid}"):
                    if eamt <= 0:
                        st.error("Amount must be greater than zero.")
                    else:
                        execute("UPDATE income SET income_date=?, category_id=?, amount=?, description=? WHERE id=?",
                                (ed.isoformat(), int(cats.loc[cats["name"] == ecat, "id"].iloc[0]), eamt, edesc.strip(), rid))
                        flash("success", "Income record updated.")
                        st.rerun()
                with b2:
                    confirm = st.checkbox("Yes, permanently delete this record", key=f"ie_cf_{rid}")
                    if st.button("🗑️ Delete record", key=f"ie_x_{rid}"):
                        if confirm:
                            execute("DELETE FROM income WHERE id=?", (rid,))
                            flash("success", "Income record deleted.")
                            st.rerun()
                        else:
                            st.error("Tick the confirmation box first.")

    with tab_sum:
        df = query("SELECT i.income_date AS d, c.name AS Category, i.amount AS Amount FROM income i "
                   "JOIN income_categories c ON c.id = i.category_id WHERE i.income_date BETWEEN ? AND ?", year_range(y))
        if df.empty:
            st.info(f"No income recorded in {y}.")
        else:
            df["Month"] = pd.to_datetime(df["d"]).dt.month
            this = df[df["Month"] == m].groupby("Category", as_index=False)["Amount"].sum()
            year = df.groupby("Category", as_index=False)["Amount"].sum()
            a, b = st.columns(2)
            with a:
                st.subheader(f"{MONTH_NAMES[m - 1]} {y}")
                st.metric("Total monthly income", money(this["Amount"].sum()))
                show_table(this.sort_values("Amount", ascending=False), money_cols=["Amount"], empty_msg="No income this month.")
            with b:
                st.subheader(f"Year {y}")
                st.metric("Total annual income", money(year["Amount"].sum()))
                show_table(year.sort_values("Amount", ascending=False), money_cols=["Amount"])
            monthly = df.groupby(["Month", "Category"], as_index=False)["Amount"].sum()
            monthly["Month"] = monthly["Month"].map(lambda x: calendar.month_abbr[x])
            fig = px.bar(monthly, x="Month", y="Amount", color="Category", title=f"Income by month, {y}",
                         category_orders={"Month": list(calendar.month_abbr)[1:]})
            show_fig(fig, "inc_sum_chart")


# ---- Budget ---------------------------------------------------------------------
def page_budget(y: int, m: int) -> None:
    st.title("Monthly Budget")
    st.caption(f"Budget for {MONTH_NAMES[m - 1]} {y}. Change the month in the sidebar.")
    eb = effective_budgets(y, m)
    for r in eb.itertuples():
        if r.Status == "Exceeded":
            st.error(f"**{r.Category}** has exceeded its budget: spent {money(r.Actual)} of {money(r.Allocation)}.", icon="🚨")
        elif r.Status == "Warning (80%+)":
            st.warning(f"**{r.Category}** has used {safe_pct(r.Actual, r.Allocation):.0f}% of its budget ({money(r.Actual)} of {money(r.Allocation)}).", icon="⚠️")
        elif r.Status == "No budget set":
            st.info(f"**{r.Category}**: {money(r.Actual)} spent but no budget is set.")

    cats = expense_categories()
    saved = query("SELECT category_id, amount, carry_forward FROM budgets WHERE budget_year=? AND budget_month=?", (y, m))
    saved_map = {int(r.category_id): (float(r.amount), bool(r.carry_forward)) for r in saved.itertuples()}
    editor_df = pd.DataFrame({
        "Category": cats["name"],
        "Budget (Rs)": [saved_map.get(int(c), (0.0, False))[0] for c in cats["id"]],
        "Carry forward unused amount": [saved_map.get(int(c), (0.0, False))[1] for c in cats["id"]],
    })
    st.subheader("Set or revise the budget")
    edited = S(st.data_editor, editor_df, hide_index=True, disabled=["Category"], key=f"bud_{y}_{m}_{st.session_state.get('_ver', 0)}",
               column_config={
                   "Budget (Rs)": st.column_config.NumberColumn("Budget (Rs)", min_value=0.0, step=500.0, format="%.2f"),
                   "Carry forward unused amount": st.column_config.CheckboxColumn(
                       "Carry forward unused amount", help="Add last month's unused budget to this month."),
               })
    b1, b2 = st.columns(2)
    if b1.button("💾 Save budget", type="primary", key="bud_save"):
        with tx() as conn:
            for cid, amt, flag in zip(cats["id"], edited["Budget (Rs)"], edited["Carry forward unused amount"]):
                amt = float(amt) if pd.notna(amt) else 0.0
                if amt < 0:
                    raise ValueError("Budget cannot be negative.")
                if amt == 0 and not flag:
                    conn.execute("DELETE FROM budgets WHERE budget_year=? AND budget_month=? AND category_id=?", (y, m, int(cid)))
                else:
                    conn.execute(
                        "INSERT INTO budgets(budget_year, budget_month, category_id, amount, carry_forward) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(budget_year, budget_month, category_id) DO UPDATE SET "
                        "amount=excluded.amount, carry_forward=excluded.carry_forward",
                        (y, m, int(cid), amt, int(bool(flag))))
        flash("success", f"Budget for {MONTH_NAMES[m - 1]} {y} saved.")
        st.rerun()
    if b2.button("📋 Copy budget from previous month", key="bud_copy"):
        py, pm = month_list(y, m, 2)[0]
        with tx() as conn:
            n = conn.execute(
                "INSERT INTO budgets(budget_year, budget_month, category_id, amount, carry_forward) "
                "SELECT ?, ?, category_id, amount, carry_forward FROM budgets WHERE budget_year=? AND budget_month=? "
                "ON CONFLICT(budget_year, budget_month, category_id) DO UPDATE SET "
                "amount=excluded.amount, carry_forward=excluded.carry_forward", (y, m, py, pm)).rowcount
        if n:
            flash("success", f"Copied {n} budget lines from {MONTH_NAMES[pm - 1]} {py}.")
            reset_forms()
        else:
            flash("warning", f"There is no budget for {MONTH_NAMES[pm - 1]} {py} to copy.")
        st.rerun()

    st.subheader("Budget vs actual")
    if eb.empty:
        st.info("Enter budget amounts above to compare them with actual spending.")
        return
    total = {"Category": "TOTAL", "Budget": eb["Budget"].sum(), "Carry-forward": eb["Carry-forward"].sum(),
             "Allocation": eb["Allocation"].sum(), "Actual": eb["Actual"].sum(),
             "Remaining": eb["Allocation"].sum() - eb["Actual"].sum(),
             "Used %": safe_pct(eb["Actual"].sum(), eb["Allocation"].sum()), "Status": ""}
    view = pd.concat([eb.drop(columns=["category_id", "carry_flag"]), pd.DataFrame([total])], ignore_index=True)
    show_table(view, money_cols=["Budget", "Carry-forward", "Allocation", "Actual", "Remaining"], pct_cols=["Used %"])
    csv_download(view, f"budget_vs_actual_{y}_{m:02d}.csv")


# ---- Expenses ---------------------------------------------------------------------
SOURCE_LABEL = {"manual": "Manual", "grocery": "Grocery module", "vehicle": "Vehicle module", "bill": "Bill payment"}


def expense_period_pivot(period: str, year: int, by_sub: bool = False) -> pd.DataFrame:
    df = query("SELECT e.expense_date AS d, c.name AS Category, COALESCE(s.name, '(none)') AS Subcategory, e.amount AS Amount "
               "FROM expenses e JOIN expense_categories c ON c.id = e.category_id "
               "LEFT JOIN subcategories s ON s.id = e.subcategory_id")
    if df.empty:
        return df
    dt = pd.to_datetime(df["d"])
    if period == "Monthly":
        df = df[dt.dt.year == year]
        df["P"] = pd.to_datetime(df["d"]).dt.month.map(lambda x: calendar.month_abbr[x])
        order = list(calendar.month_abbr)[1:]
    elif period == "Quarterly":
        df = df[dt.dt.year == year]
        df["P"] = "Q" + pd.to_datetime(df["d"]).dt.quarter.astype(str)
        order = ["Q1", "Q2", "Q3", "Q4"]
    else:
        df["P"] = dt.dt.year.astype(str)
        order = sorted(df["P"].unique())
    if df.empty:
        return df
    idx = ["Category", "Subcategory"] if by_sub else ["Category"]
    pv = df.pivot_table(index=idx, columns="P", values="Amount", aggfunc="sum", fill_value=0.0)
    pv = pv[[c for c in order if c in pv.columns]]
    pv["Total"] = pv.sum(axis=1)
    pv = pv.sort_values("Total", ascending=False)
    pv.loc[("TOTAL",) + ("",) * (len(idx) - 1) if by_sub else "TOTAL"] = pv.sum()
    return pv.reset_index()


def page_expenses(y: int, m: int) -> None:
    st.title("Expenses")
    tab_add, tab_rec, tab_cat, tab_sum = st.tabs(["➕ Add expense", "📋 Records (edit / delete)", "🗂️ Categories", "📊 Summary reports"])
    cats = expense_categories()

    with tab_add:
        c1, c2 = st.columns(2)
        d = c1.date_input("Transaction date", value=date.today(), format="DD-MM-YYYY", key=k("ex_date"))
        with c1:
            cid, cname = pick(cats, "Category", k("ex_cat"))
        subs = subcategories(cid) if cid else pd.DataFrame(columns=["id", "name"])
        sub_names = ["(none)"] + subs["name"].tolist()
        sub = c2.selectbox("Subcategory", sub_names, key=k(f"ex_sub_{cid}"))
        amt = c2.number_input("Amount (Rs)", min_value=0.0, step=100.0, format="%.2f", key=k("ex_amt"))
        pay = c1.selectbox("Payment method", PAYMENT_METHODS, key=k("ex_pay"))
        vendor = c2.text_input("Vendor or shop name", key=k("ex_vendor"), max_chars=100)
        desc = c1.text_input("Description", key=k("ex_desc"), max_chars=200)
        receipt = c2.text_input("Receipt / invoice reference (optional)", key=k("ex_rec"), max_chars=60)
        allow = dup_checkbox("expense")
        if S(st.button, "💾 Save expense", type="primary", key=k("ex_save")):
            if amt <= 0:
                st.error("Please enter an amount greater than zero.")
            elif cid is None:
                st.error("Please choose a category.")
            else:
                sub_id = int(subs.loc[subs["name"] == sub, "id"].iloc[0]) if sub != "(none)" else None
                dup = scalar("SELECT COUNT(*) FROM expenses WHERE expense_date=? AND category_id=? AND ABS(amount-?)<0.005 "
                             "AND vendor=? AND description=? AND source='manual'",
                             (d.isoformat(), cid, amt, vendor.strip(), desc.strip())) > 0
                if dup_gate("expense", dup, allow):
                    execute("INSERT INTO expenses(expense_date, category_id, subcategory_id, amount, payment_method, vendor, "
                            "description, receipt_ref) VALUES (?,?,?,?,?,?,?,?)",
                            (d.isoformat(), cid, sub_id, amt, pay, vendor.strip(), desc.strip(), receipt.strip()))
                    done("expense", f"Expense of {money(amt)} saved under {cname}.")
        st.caption("Grocery purchases, vehicle costs and bill payments recorded in their own sections also appear in your expense records automatically.")

    with tab_rec:
        choice = period_choice("ex_period")
        start, end = period_bounds(choice, y, m)
        df = query(
            "SELECT e.id, e.expense_date AS Date, c.name AS Category, COALESCE(s.name,'') AS Subcategory, "
            "e.amount AS Amount, e.payment_method AS Payment, e.vendor AS Vendor, e.description AS Description, "
            "e.receipt_ref AS Receipt, e.source AS Source FROM expenses e "
            "JOIN expense_categories c ON c.id = e.category_id LEFT JOIN subcategories s ON s.id = e.subcategory_id "
            "WHERE e.expense_date BETWEEN ? AND ? ORDER BY e.expense_date DESC, e.id DESC", (start, end))
        f1, f2, f3 = st.columns(3)
        sel_cats = f1.multiselect("Filter by category", cats["name"].tolist(), key="ex_f_cat")
        sel_pay = f2.multiselect("Payment method", PAYMENT_METHODS, key="ex_f_pay")
        text = f3.text_input("Search vendor / description", key="ex_f_text")
        if sel_cats:
            df = df[df["Category"].isin(sel_cats)]
        if sel_pay:
            df = df[df["Payment"].isin(sel_pay)]
        if text:
            df = df[df["Vendor"].str.contains(text, case=False, na=False) | df["Description"].str.contains(text, case=False, na=False)]
        st.metric("Total expenditure shown", money(df["Amount"].sum() if not df.empty else 0))
        view = df.assign(Source=df["Source"].map(SOURCE_LABEL)).drop(columns="id")
        show_table(view, money_cols=["Amount"], date_cols=["Date"], empty_msg="No expenses for this selection.")
        csv_download(view, f"expenses_{choice.replace(' ', '_').lower()}.csv", date_cols=["Date"])

        if not df.empty:
            st.divider()
            st.subheader("Edit or delete a record")
            labels = {int(r.id): f"{fmt_date(r.Date)} | {r.Category} | {money(r.Amount)} | {str(r.Vendor)[:20]} {str(r.Description)[:25]}"
                      for r in df.itertuples()}
            rid = st.selectbox("Choose a record", list(labels), format_func=labels.get, index=None,
                               placeholder="Select a record...", key="ex_edit_pick")
            if rid is not None:
                row = df[df["id"] == rid].iloc[0]
                if row["Source"] in ("grocery", "vehicle"):
                    where = "Groceries" if row["Source"] == "grocery" else "Vehicles"
                    st.info(f"This expense was created by the **{where}** section. Delete or re-enter it there so that both stay consistent.")
                else:
                    e1, e2 = st.columns(2)
                    ed = e1.date_input("Date", value=date.fromisoformat(row["Date"]), format="DD-MM-YYYY", key=f"ee_d_{rid}")
                    names = cats["name"].tolist()
                    ecat = e2.selectbox("Category", names, index=names.index(row["Category"]), key=f"ee_c_{rid}")
                    ecid = int(cats.loc[cats["name"] == ecat, "id"].iloc[0])
                    esubs = subcategories(ecid)
                    opts = ["(none)"] + esubs["name"].tolist()
                    esub = e1.selectbox("Subcategory", opts, index=opts.index(row["Subcategory"]) if row["Subcategory"] in opts else 0,
                                        key=f"ee_s_{rid}_{ecid}")
                    eamt = e2.number_input("Amount (Rs)", min_value=0.0, value=float(row["Amount"]), step=100.0, format="%.2f", key=f"ee_a_{rid}")
                    epay = e1.selectbox("Payment method", PAYMENT_METHODS,
                                        index=PAYMENT_METHODS.index(row["Payment"]) if row["Payment"] in PAYMENT_METHODS else 0, key=f"ee_p_{rid}")
                    evend = e2.text_input("Vendor", value=row["Vendor"], key=f"ee_v_{rid}", max_chars=100)
                    edesc = e1.text_input("Description", value=row["Description"], key=f"ee_t_{rid}", max_chars=200)
                    erec = e2.text_input("Receipt reference", value=row["Receipt"], key=f"ee_r_{rid}", max_chars=60)
                    b1, b2 = st.columns(2)
                    if b1.button("💾 Save changes", type="primary", key=f"ee_save_{rid}"):
                        if eamt <= 0:
                            st.error("Amount must be greater than zero.")
                        else:
                            sid = int(esubs.loc[esubs["name"] == esub, "id"].iloc[0]) if esub != "(none)" else None
                            execute("UPDATE expenses SET expense_date=?, category_id=?, subcategory_id=?, amount=?, payment_method=?, "
                                    "vendor=?, description=?, receipt_ref=? WHERE id=?",
                                    (ed.isoformat(), ecid, sid, eamt, epay, evend.strip(), edesc.strip(), erec.strip(), rid))
                            flash("success", "Expense updated.")
                            st.rerun()
                    with b2:
                        confirm = st.checkbox("Yes, permanently delete this record", key=f"ee_cf_{rid}")
                        if st.button("🗑️ Delete record", key=f"ee_x_{rid}"):
                            if confirm:
                                execute("DELETE FROM expenses WHERE id=?", (rid,))
                                flash("success", "Expense deleted.")
                                st.rerun()
                            else:
                                st.error("Tick the confirmation box first.")

    with tab_cat:
        st.subheader("Add a category or subcategory")
        a, b = st.columns(2)
        with a:
            new_cat = st.text_input("New category name", key=k("cat_new"), max_chars=60)
            if S(st.button, "Add category", key=k("cat_new_btn")):
                err = valid_text(new_cat, "Category name", 60)
                if err:
                    st.error(err)
                elif new_cat.strip().lower() in [n.lower() for n in cats["name"]]:
                    st.error("That category already exists.")
                else:
                    execute("INSERT INTO expense_categories(name) VALUES (?)", (new_cat.strip(),))
                    done("cat", f"Category '{new_cat.strip()}' added.")
        with b:
            pcid, pname = pick(cats, "Parent category", k("sub_parent"))
            new_sub = st.text_input("New subcategory name", key=k("sub_new"), max_chars=60,
                                    help="For separate pocket-money records per child, add e.g. 'Pocket money - Ayesha'.")
            if S(st.button, "Add subcategory", key=k("sub_new_btn")):
                err = valid_text(new_sub, "Subcategory name", 60)
                if err:
                    st.error(err)
                elif pcid is None:
                    st.error("Choose a parent category.")
                elif new_sub.strip().lower() in [n.lower() for n in subcategories(pcid)["name"]]:
                    st.error("That subcategory already exists in this category.")
                else:
                    execute("INSERT INTO subcategories(category_id, name) VALUES (?,?)", (pcid, new_sub.strip()))
                    done("sub", f"Subcategory '{new_sub.strip()}' added to {pname}.")
        st.subheader("Existing categories")
        allsubs = subcategories()
        show_table(allsubs[["category", "name"]].rename(columns={"category": "Category", "name": "Subcategory"}))
        with st.expander("Delete an unused category or subcategory"):
            kind = st.radio("What do you want to delete?", ["Subcategory", "Category"], horizontal=True, key="cat_del_kind")
            if kind == "Subcategory" and not allsubs.empty:
                labels = {int(r.id): f"{r.category} → {r.name}" for r in allsubs.itertuples()}
                sid = st.selectbox("Subcategory", list(labels), format_func=labels.get, key="cat_del_sub")
                used = scalar("SELECT (SELECT COUNT(*) FROM expenses WHERE subcategory_id=?) + "
                              "(SELECT COUNT(*) FROM recurring_bills WHERE subcategory_id=?)", (sid, sid))
                ok = st.checkbox("Yes, delete this subcategory", key="cat_del_sub_ok")
                if st.button("🗑️ Delete subcategory", key="cat_del_sub_btn"):
                    if used:
                        st.error(f"Cannot delete: it is used by {int(used)} record(s).")
                    elif not ok:
                        st.error("Tick the confirmation box first.")
                    else:
                        execute("DELETE FROM subcategories WHERE id=?", (sid,))
                        flash("success", "Subcategory deleted.")
                        st.rerun()
            elif kind == "Category" and not cats.empty:
                cid2, cname2 = pick(cats, "Category", "cat_del_cat")
                used = scalar("SELECT (SELECT COUNT(*) FROM expenses WHERE category_id=?) + (SELECT COUNT(*) FROM budgets WHERE category_id=?) + "
                              "(SELECT COUNT(*) FROM recurring_bills WHERE category_id=?)", (cid2, cid2, cid2))
                ok = st.checkbox("Yes, delete this category and its subcategories", key="cat_del_cat_ok")
                if st.button("🗑️ Delete category", key="cat_del_cat_btn"):
                    if cname2 in (GROCERY_CAT, UTILITY_CAT, VEHICLE_CAT):
                        st.error("This category is used by the Groceries, Bills and Vehicles sections and cannot be deleted.")
                    elif used:
                        st.error(f"Cannot delete: it is used by {int(used)} record(s).")
                    elif not ok:
                        st.error("Tick the confirmation box first.")
                    else:
                        execute("DELETE FROM expense_categories WHERE id=?", (cid2,))
                        flash("success", "Category deleted.")
                        st.rerun()

    with tab_sum:
        r1, r2, r3 = st.columns(3)
        period = r1.radio("Report period", ["Monthly", "Quarterly", "Annual"], horizontal=True, key="ex_sum_period")
        by_sub = r2.checkbox("Break down by subcategory", key="ex_sum_sub")
        yr = r3.number_input("Year", min_value=2000, max_value=2100, value=int(y), step=1, key="ex_sum_year",
                             disabled=(period == "Annual"))
        pv = expense_period_pivot(period, int(yr), by_sub)
        money_cols = [c for c in pv.columns if c not in ("Category", "Subcategory")] if not pv.empty else []
        show_table(pv, money_cols=money_cols, empty_msg="No expenses recorded for this period.")
        csv_download(pv, f"expense_summary_{period.lower()}_{int(yr)}.csv")


# ---- Groceries ------------------------------------------------------------------
NEW_SHOP = "➕ Add a new shop..."
NEW_PRODUCT = "➕ New product..."
AUTO_SHOP = "Auto (cheapest)"
WINDOWS = {"Last 3 months": 92, "Last 6 months": 183, "Last 12 months": 366, "All time": None}
IMPORT_REQUIRED = ["date", "shop", "product", "pack_qty", "pack_unit", "qty_bought", "unit_price"]
IMPORT_COLUMNS = IMPORT_REQUIRED + ["brand", "category", "price_includes_tax", "tax_rate", "discount",
                                    "discount_timing", "other_tax", "total_paid_override", "payment_method"]


def window_start(label: str) -> str | None:
    days = WINDOWS[label]
    return None if days is None else (date.today() - timedelta(days=days)).isoformat()


def purchases_df(start: str = "0000-01-01", end: str = "9999-12-31") -> pd.DataFrame:
    return query(
        """SELECT g.id, g.purchase_date AS date, s.name AS shop,
                  p.name || CASE WHEN p.brand <> '' THEN ' (' || p.brand || ')' ELSE '' END AS item,
                  p.category, g.total_paid, g.tax_amount, g.other_tax, g.taxable_amount, g.tax_rate,
                  g.discount, g.base_qty, g.family, g.product_id, g.shop_id
           FROM grocery_purchases g JOIN shops s ON s.id = g.shop_id JOIN grocery_products p ON p.id = g.product_id
           WHERE g.purchase_date BETWEEN ? AND ? ORDER BY g.purchase_date DESC, g.id DESC""", (start, end))


def grocery_export_df() -> pd.DataFrame:
    df = query(
        """SELECT g.purchase_date, s.name AS shop, p.name AS product, p.brand, p.category, g.pack_qty, g.pack_unit,
                  g.qty_bought, g.unit_price, g.price_includes_tax, g.tax_rate, g.discount, g.discount_timing,
                  g.other_tax, g.total_paid, g.taxable_amount, g.tax_amount, g.unit_cost, g.family
           FROM grocery_purchases g JOIN shops s ON s.id = g.shop_id JOIN grocery_products p ON p.id = g.product_id
           ORDER BY g.purchase_date, g.id""")
    if df.empty:
        return df
    out = pd.DataFrame({
        "date": [fmt_date(d) for d in df["purchase_date"]], "shop": df["shop"], "product": df["product"],
        "brand": df["brand"], "category": df["category"], "pack_qty": df["pack_qty"], "pack_unit": df["pack_unit"],
        "qty_bought": df["qty_bought"], "unit_price": df["unit_price"],
        "price_includes_tax": df["price_includes_tax"].map({1: "yes", 0: "no"}), "tax_rate": df["tax_rate"],
        "discount": df["discount"], "discount_timing": df["discount_timing"], "other_tax": df["other_tax"],
        "total_paid_override": df["total_paid"], "taxable_amount": df["taxable_amount"], "gst_amount": df["tax_amount"],
        "comparable_unit_cost": df["unit_cost"], "per": df["family"].map(FAMILY_LABEL),
    })
    return out


def parse_date_flexible(value) -> date | None:
    if isinstance(value, (datetime, pd.Timestamp)):
        return value.date()
    text = str(value).strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def to_bool(value) -> bool:
    return str(value).strip().lower() in ("yes", "y", "true", "1", "inclusive", "included")


def num(value, default: float = 0.0) -> float | None:
    """Parse a number; blank -> default; invalid -> None."""
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return default
    try:
        return float(str(value).replace(",", "").replace("Rs", "").strip())
    except ValueError:
        return None


def grocery_key(d: str, shop: str, product: str, brand: str, pack_qty: float, unit: str, qty: float, price: float) -> tuple:
    return (d, shop.strip().lower(), product.strip().lower(), brand.strip().lower(),
            round(pack_qty, 4), unit, round(qty, 4), round(price, 4))


def existing_grocery_keys() -> set:
    df = query("""SELECT g.purchase_date, s.name, p.name AS pn, p.brand, g.pack_qty, g.pack_unit, g.qty_bought, g.unit_price
                  FROM grocery_purchases g JOIN shops s ON s.id = g.shop_id JOIN grocery_products p ON p.id = g.product_id""")
    return {grocery_key(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7]) for r in df.itertuples(index=False)}


def validate_grocery_import(df: pd.DataFrame) -> tuple[list[dict], pd.DataFrame]:
    df = df.copy()
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    missing = [c for c in IMPORT_REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("Missing required column(s): " + ", ".join(missing))
    seen = existing_grocery_keys()
    valid, report = [], []
    for i, row in enumerate(df.to_dict("records"), start=2):  # row 1 is the header
        def get(col, default=""):
            v = row.get(col, default)
            return default if v is None or (isinstance(v, float) and pd.isna(v)) else v
        problems: list[str] = []
        d = parse_date_flexible(get("date"))
        if d is None:
            problems.append("invalid date (use DD-MM-YYYY)")
        elif d > date.today() + timedelta(days=1):
            problems.append("date is in the future")
        shop, product = str(get("shop")).strip(), str(get("product")).strip()
        if not shop:
            problems.append("shop is empty")
        if not product:
            problems.append("product is empty")
        unit = normalise_unit(get("pack_unit"))
        if unit is None:
            problems.append(f"unknown unit '{get('pack_unit')}'")
        nums = {c: num(get(c), 0.0) for c in ("pack_qty", "qty_bought", "unit_price", "tax_rate", "discount", "other_tax", "total_paid_override")}
        for c, v in nums.items():
            if v is None:
                problems.append(f"{c} is not a number")
        rec = None
        if not problems:
            timing = "After tax" if "after" in str(get("discount_timing")).lower() else "Before tax"
            category = str(get("category")).strip()
            rec = {"date": d.isoformat(), "shop": shop, "product": product, "brand": str(get("brand")).strip(),
                   "category": category if category in GROCERY_PRODUCT_CATEGORIES else "Other household items",
                   "pack_qty": nums["pack_qty"], "pack_unit": unit, "qty": nums["qty_bought"],
                   "unit_price": nums["unit_price"], "includes_tax": to_bool(get("price_includes_tax")),
                   "tax_rate": nums["tax_rate"], "discount": nums["discount"], "discount_timing": timing,
                   "other_tax": nums["other_tax"], "total_override": nums["total_paid_override"],
                   "payment_method": str(get("payment_method")).strip() if str(get("payment_method")).strip() in PAYMENT_METHODS else "Cash"}
            if rec["unit_price"] <= 0:
                problems.append("unit_price must be greater than zero")
            else:
                try:
                    calc_grocery_line(rec["unit_price"], rec["qty"], rec["pack_qty"], unit, rec["includes_tax"], rec["tax_rate"],
                                      rec["discount"], timing, rec["other_tax"], rec["total_override"])
                except ValueError as exc:
                    problems.append(str(exc).rstrip("."))
        status = "OK"
        if problems:
            status, rec = "Error", None
        else:
            key = grocery_key(rec["date"], shop, product, rec["brand"], rec["pack_qty"], unit, rec["qty"], rec["unit_price"])
            if key in seen:
                status, rec = "Duplicate - skipped", None
            else:
                seen.add(key)
                valid.append(rec)
        report.append({"Row": i, "Status": status, "Problem": "; ".join(problems),
                       "Date": str(get("date")), "Shop": shop, "Product": product})
    return valid, pd.DataFrame(report)


def grocery_add_tab() -> None:
    if "_g_shop_next" in st.session_state:
        st.session_state["g_shop"] = st.session_state.pop("_g_shop_next")
    shops = shops_df()
    prods = query("SELECT id, name, brand, category FROM grocery_products ORDER BY name, brand")
    taxes = query("SELECT name, rate FROM taxes WHERE is_active = 1 ORDER BY rate, name")

    c1, c2, c3 = st.columns(3)
    d = c1.date_input("Purchase date", value=date.today(), format="DD-MM-YYYY", key="g_date")
    shop_sel = c2.selectbox("Shop", shops["name"].tolist() + [NEW_SHOP], key="g_shop")
    pay = c3.selectbox("Paid by", PAYMENT_METHODS, key="g_pay")
    shop_name = shop_sel
    if shop_sel == NEW_SHOP:
        shop_name = st.text_input("New shop name", key=k("g_newshop"), max_chars=80)

    labels = {int(r.id): (f"{r.name} ({r.brand})" if r.brand else r.name) for r in prods.itertuples()}
    p_sel = st.selectbox("Product", [NEW_PRODUCT] + list(labels), key=k("g_prod"),
                         format_func=lambda x: x if x == NEW_PRODUCT else labels[x])
    if p_sel == NEW_PRODUCT:
        a, b, c = st.columns(3)
        pname = a.text_input("Product name (e.g. Basmati rice)", key=k("g_pname"), max_chars=100)
        brand = b.text_input("Brand (optional)", key=k("g_brand"), max_chars=60)
        category = c.selectbox("Product category", GROCERY_PRODUCT_CATEGORIES, key=k("g_pcat"))
    else:
        prow = prods[prods["id"] == p_sel].iloc[0]
        pname, brand, category = prow["name"], prow["brand"], prow["category"]
        last = query("SELECT s.name, g.unit_cost, g.family, g.purchase_date FROM grocery_purchases g JOIN shops s ON s.id=g.shop_id "
                     "WHERE g.product_id=? ORDER BY g.purchase_date DESC, g.id DESC LIMIT 1", (int(p_sel),))
        st.caption(f"Category: {category}" + (f"  •  Last bought {fmt_date(last.iloc[0, 3])} at {last.iloc[0, 0]}: "
                   f"{money(last.iloc[0, 1])} per {FAMILY_LABEL[last.iloc[0, 2]]}" if not last.empty else ""))

    a, b, c, e = st.columns(4)
    pack_qty = a.number_input("Pack size", min_value=0.0, value=1.0, step=0.5, format="%.3f", key=k("g_pack"))
    unit = b.selectbox("Unit", list(UNIT_INFO), index=list(UNIT_INFO).index("kg"), key=k("g_unit"))
    qty = c.number_input("Number of packs bought", min_value=0.0, value=1.0, step=1.0, format="%.2f", key=k("g_qty"))
    price = e.number_input("Price per pack (Rs)", min_value=0.0, step=10.0, format="%.2f", key=k("g_price"))

    t1, t2 = st.columns(2)
    tax_opts = [f"{r.name} ({r.rate:g}%)" for r in taxes.itertuples()] + ["Custom rate..."]
    tsel = t1.selectbox("Sales tax / GST", tax_opts, index=min(1, len(tax_opts) - 1), key=k("g_tax"))
    if tsel == "Custom rate...":
        rate = t2.number_input("Custom tax rate (%)", min_value=0.0, max_value=100.0, step=0.5, key=k("g_rate"))
    else:
        rate = float(taxes.iloc[tax_opts.index(tsel)]["rate"])
        t2.caption(f"Tax rate used: {rate:g}%")
    includes = st.radio("The price shown is", ["Tax-inclusive (tax already in the price)", "Tax-exclusive (tax added at the till)"],
                        horizontal=True, key=k("g_incl")).startswith("Tax-inclusive")
    d1, d2, d3, d4 = st.columns(4)
    discount = d1.number_input("Discount on this line (Rs)", min_value=0.0, step=10.0, format="%.2f", key=k("g_disc"))
    timing = d2.radio("Discount applied", ["Before tax", "After tax"], horizontal=True, key=k("g_timing"),
                      help="Before tax: tax is charged on the discounted price.  After tax: tax is charged on the full price and the discount comes off the final bill.")
    other = d3.number_input("Other taxes / charges (Rs)", min_value=0.0, step=1.0, format="%.2f", key=k("g_other"))
    override = d4.number_input("Actual total on receipt (optional)", min_value=0.0, step=1.0, format="%.2f", key=k("g_over"),
                               help="Leave 0 to use the calculated total.")

    calc = None
    if price > 0 and pack_qty > 0 and qty > 0:
        try:
            calc = calc_grocery_line(price, qty, pack_qty, unit, includes, rate, discount, timing, other, override)
        except ValueError as exc:
            st.error(str(exc))
    if calc:
        with st.container(border=True):
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Amount before tax", money(calc["taxable"]))
            m2.metric("Sales tax / GST", money(calc["gst"]))
            m3.metric("Other taxes", money(calc["other_tax"]))
            m4.metric("Total payable", money(calc["total"]))
            m5.metric(f"Cost per {FAMILY_LABEL[calc['family']]}", money(calc["unit_cost"]))

    allow = dup_checkbox("grocery")
    if S(st.button, "💾 Save purchase", type="primary", key=k("g_save")):
        problems = []
        if not (shop_name or "").strip():
            problems.append("Please enter the shop name.")
        if not (pname or "").strip():
            problems.append("Please enter the product name.")
        if pack_qty <= 0 or qty <= 0:
            problems.append("Pack size and number of packs must be greater than zero.")
        if price <= 0:
            problems.append("Please enter the price per pack.")
        if calc is None and not problems:
            problems.append("The amounts entered are not valid.")
        if problems:
            for msg in problems:
                st.error(msg)
        else:
            dup = scalar(
                """SELECT COUNT(*) FROM grocery_purchases g JOIN shops s ON s.id = g.shop_id
                   JOIN grocery_products p ON p.id = g.product_id WHERE g.purchase_date=? AND s.name=? AND p.name=? AND p.brand=?
                   AND g.pack_qty=? AND g.pack_unit=? AND g.qty_bought=? AND g.unit_price=?""",
                (d.isoformat(), shop_name.strip(), pname.strip(), (brand or "").strip(), pack_qty, unit, qty, price)) > 0
            if dup_gate("grocery", dup, allow):
                rec = {"date": d.isoformat(), "shop": shop_name.strip(), "product": pname.strip(), "brand": (brand or "").strip(),
                       "category": category, "pack_qty": pack_qty, "pack_unit": unit, "qty": qty, "unit_price": price,
                       "includes_tax": includes, "tax_rate": rate, "discount": discount, "discount_timing": timing,
                       "other_tax": other, "total_override": override, "payment_method": pay}
                with tx() as conn:
                    save_grocery_purchase(conn, rec)
                st.session_state["_g_shop_next"] = shop_name.strip()
                done("grocery", f"Saved: {pname.strip()} from {shop_name.strip()} - total {money(calc['total'])}.")


def grocery_records_tab(y: int, m: int) -> None:
    choice = period_choice("gr_period")
    start, end = period_bounds(choice, y, m)
    df = purchases_df(start, end)
    shops = shops_df()
    f1, f2 = st.columns(2)
    sel_shops = f1.multiselect("Filter by shop", shops["name"].tolist(), key="gr_f_shop")
    text = f2.text_input("Search product", key="gr_f_text")
    if sel_shops:
        df = df[df["shop"].isin(sel_shops)]
    if text:
        df = df[df["item"].str.contains(text, case=False, na=False)]
    if df.empty:
        st.info("No grocery purchases for this selection.")
        return
    detail = query(
        """SELECT g.id, g.pack_qty AS "Pack size", g.pack_unit AS Unit, g.qty_bought AS Qty, g.unit_price AS "Price per pack",
                  CASE g.price_includes_tax WHEN 1 THEN 'Yes' ELSE 'No' END AS "Price incl. tax", g.discount AS Discount,
                  g.discount_timing AS "Discount timing", g.unit_cost AS "Comparable cost"
           FROM grocery_purchases g""")
    view = df.merge(detail, on="id")
    view["Per"] = view["family"].map(FAMILY_LABEL)
    view = view.rename(columns={"date": "Date", "shop": "Shop", "item": "Product", "category": "Category", "tax_rate": "Tax rate %",
                                "taxable_amount": "Amount before tax", "tax_amount": "GST / sales tax", "other_tax": "Other tax",
                                "total_paid": "Total paid"})
    cols = ["Date", "Shop", "Product", "Category", "Pack size", "Unit", "Qty", "Price per pack", "Price incl. tax", "Tax rate %",
            "Discount", "Discount timing", "Amount before tax", "GST / sales tax", "Other tax", "Total paid", "Comparable cost", "Per"]
    m1, m2, m3 = st.columns(3)
    m1.metric("Total paid", money(view["Total paid"].sum()))
    m2.metric("Tax paid", money((view["GST / sales tax"] + view["Other tax"]).sum()))
    m3.metric("Purchases", f"{len(view):,}")
    show_table(view[cols], money_cols=["Price per pack", "Discount", "Amount before tax", "GST / sales tax", "Other tax",
                                       "Total paid", "Comparable cost"], date_cols=["Date"], num_cols=["Pack size", "Qty"])
    st.caption("'Comparable cost' is the final price paid (after discount and tax) per kg, litre or piece.")

    st.divider()
    st.subheader("Delete purchases")
    labels = {int(i): f"{fmt_date(d)} | {s_} | {p} | {money(t)}"
              for i, d, s_, p, t in zip(view["id"], view["Date"], view["Shop"], view["Product"], view["Total paid"])}
    chosen = st.multiselect("Choose purchases to delete (the linked expense is removed too)", list(labels), format_func=labels.get, key="gr_del_pick")
    ok = st.checkbox("Yes, permanently delete the selected purchases", key="gr_del_ok")
    if st.button("🗑️ Delete selected", key="gr_del_btn"):
        if not chosen:
            st.error("Select at least one purchase.")
        elif not ok:
            st.error("Tick the confirmation box first.")
        else:
            delete_grocery_purchases([int(x) for x in chosen])
            flash("success", f"{len(chosen)} purchase(s) deleted.")
            st.rerun()
    st.caption("To correct a purchase, delete it and enter it again.")


def comparison_controls(prefix: str):
    c1, c2, c3 = st.columns(3)
    basis = c1.selectbox("Compare using", list(BASIS_COLUMN), key=f"{prefix}_basis",
                         help="Which recorded unit cost represents each shop.")
    window = c2.selectbox("Use purchases from", list(WINDOWS), index=1, key=f"{prefix}_win")
    return basis, window, c3


def grocery_comparison_tab() -> None:
    basis, window, c3 = comparison_controls("gc")
    cat_sel = c3.multiselect("Product category", GROCERY_PRODUCT_CATEGORIES, key="gc_cat")
    since = window_start(window)
    comp, long, index_df = build_comparison(basis, since)
    if comp.empty:
        st.info("No grocery prices recorded in this period yet. Add purchases from at least two shops to compare them.")
        return
    cat_map = dict(query("SELECT id, category FROM grocery_products").itertuples(index=False))
    if cat_sel:
        comp = comp[comp["product_id"].map(cat_map).isin(cat_sel)]
    text = st.text_input("Search product", key="gc_text")
    if text:
        comp = comp[comp["item"].str.contains(text, case=False, na=False)]
    if comp.empty:
        st.info("No products match.")
        return
    savings = potential_savings(comp, since, None)
    multi = comp[comp["Shops compared"] >= 2]
    m1, m2, m3 = st.columns(3)
    m1.metric("Products compared across shops", f"{len(multi):,}")
    m2.metric("Products with one shop only", f"{len(comp) - len(multi):,}")
    m3.metric("Potential saving on purchases in this period", money(savings["Potential saving"].sum() if not savings.empty else 0))

    fixed = {"product_id", "item", "family", "Shops compared", "Cheapest shop", "Cheapest price", "Highest price", "Difference", "Difference %", "Per"}
    shop_cols = [c for c in comp.columns if c not in fixed]
    disp = comp.rename(columns={"item": "Product"})[["Product", "Per"] + shop_cols + ["Cheapest shop", "Cheapest price", "Highest price",
                                                                                   "Difference", "Difference %", "Shops compared"]]
    money_cols = shop_cols + ["Cheapest price", "Highest price", "Difference"]

    def highlight(row):
        return ["background-color: rgba(46,158,107,0.35); font-weight: 600" if (c in shop_cols and pd.notna(row[c])
                and pd.notna(row["Cheapest price"]) and abs(row[c] - row["Cheapest price"]) < 1e-9) else "" for c in row.index]

    fmt = {c: "{:,.2f}" for c in money_cols}
    fmt["Difference %"] = "{:,.1f}%"
    st.subheader("Cost per kg / litre / piece, after discount and tax (Rs)")
    S(st.dataframe, disp.style.format(fmt, na_rep="–").apply(highlight, axis=1), hide_index=True)
    st.caption("Packs of different sizes are converted to a common unit (per kg, per litre or per piece) before comparing. "
               "Green = cheapest shop. Prices include tax and are net of discounts. Products sold in one shop only cannot be compared yet.")
    csv_download(disp, "grocery_price_comparison.csv")

    if not index_df.empty:
        st.subheader("Which shop is cheapest overall?")
        show_table(index_df, num_cols=["Price index"])
        st.caption("Price index 100 = always the cheapest. A shop with 108 is on average 8% dearer than the cheapest option for the same products.")
    if not savings.empty:
        with st.expander("Potential savings by product"):
            show_table(savings, money_cols=["Paid", "Cost at cheapest shop", "Potential saving"])


def grocery_shopping_list_tab() -> None:
    basis, window, _ = comparison_controls("gs")
    since = window_start(window)
    comp, long, _idx = build_comparison(basis, since)
    if comp.empty:
        st.info("Record grocery purchases from your shops first. The shopping list is built from your own recorded prices.")
        return
    hist = price_history()
    last = hist.sort_values(["price_date", "id"]).groupby(["product_id", "family"], as_index=False).last()
    last["qty"] = last["base_qty"] / last["family"].map(FAMILY_DISPLAY_FACTOR)
    last_qty = {(int(r.product_id), r.family): float(r.qty) for r in last.itertuples()}
    pref = query("SELECT p.id, s.name AS shop FROM grocery_products p JOIN shops s ON s.id = p.preferred_shop_id")
    pref_map = dict(zip(pref["id"], pref["shop"]))
    shop_names = shops_df()["name"].tolist()
    rows = [{"Include": False, "Product": r.item, "Per": FAMILY_LABEL[r.family],
             "Quantity needed": round(last_qty.get((int(r.product_id), r.family), 1.0), 3),
             "Shop": pref_map.get(int(r.product_id), AUTO_SHOP), "product_id": int(r.product_id), "family": r.family}
            for r in comp.itertuples()]
    base = pd.DataFrame(rows)
    st.write("Tick the items you need, set the quantity (in kg, litres or pieces) and optionally pick a preferred shop. "
             "'Auto' uses the cheapest shop.")
    edited = S(st.data_editor, base, hide_index=True, key=f"gs_{basis}_{window}",
               column_order=["Include", "Product", "Per", "Quantity needed", "Shop"],
               disabled=["Product", "Per"],
               column_config={
                   "Quantity needed": st.column_config.NumberColumn(min_value=0.0, step=0.5, format="%.3f"),
                   "Shop": st.column_config.SelectboxColumn("Shop", options=[AUTO_SHOP] + shop_names, required=True),
               })
    if st.button("💾 Save shop preferences", key="gs_save_pref"):
        with tx() as conn:
            ids = {n: i for i, n in conn.execute("SELECT id, name FROM shops").fetchall()}
            for r in edited.itertuples():
                conn.execute("UPDATE grocery_products SET preferred_shop_id = ? WHERE id = ?",
                             (ids.get(r.Shop) if r.Shop != AUTO_SHOP else None, int(r.product_id)))
        flash("success", "Preferred shops saved.")
        st.rerun()

    chosen = edited[edited["Include"] & (edited["Quantity needed"] > 0)]
    if chosen.empty:
        st.info("Tick at least one item to build your shopping list.")
        return
    out = []
    for _, r in chosen.iterrows():
        qty_needed = float(r["Quantity needed"])
        sub = long[(long["product_id"] == r["product_id"]) & (long["family"] == r["family"])]
        prices = dict(zip(sub["shop"], sub["price"]))
        cheapest_shop = min(prices, key=prices.get)
        shop, note = cheapest_shop, ""
        if r["Shop"] != AUTO_SHOP:
            if r["Shop"] in prices:
                shop = r["Shop"]
            else:
                note = f"No price recorded at {r['Shop']}; cheapest shop used"
        est = qty_needed * prices[shop]
        best = qty_needed * prices[cheapest_shop]
        out.append({"Shop": shop, "Product": r["Product"], "Quantity": qty_needed, "Per": r["Per"], "Cost per unit": prices[shop],
                    "Estimated cost": est, "Extra vs cheapest": est - best, "Note": note})
    res = pd.DataFrame(out).sort_values(["Shop", "Product"])
    st.subheader("Suggested shopping list")
    show_table(res, money_cols=["Cost per unit", "Estimated cost", "Extra vs cheapest"], num_cols=["Quantity"])
    per_shop = res.groupby("Shop", as_index=False).agg(Items=("Product", "size"), **{"Estimated cost": ("Estimated cost", "sum")})
    a, b = st.columns(2)
    with a:
        st.subheader("Total per shop")
        show_table(per_shop, money_cols=["Estimated cost"])
    with b:
        st.metric("Estimated total", money(res["Estimated cost"].sum()))
        extra = res["Extra vs cheapest"].sum()
        st.metric("Extra cost versus always using the cheapest shop", money(extra))
    st.caption("Estimates use your recorded final prices (after discount and tax); real prices on the day may differ.")
    csv_download(res, "shopping_list.csv")


def grocery_reports_tab(y: int, m: int) -> None:
    kinds = ["Weekly grocery report", "Monthly grocery report", "Shop-wise expenditure", "Item-wise expenditure",
             "Cheapest shop report", "Historical price trends", "Potential savings report", "Tax paid on groceries"]
    c1, c2 = st.columns(2)
    kind = c1.selectbox("Report", kinds, key="grep_kind")
    choice = c2.radio("Period", ["Selected month", "Selected year", "All time"], index=1, horizontal=True, key="grep_period")
    start, end = period_bounds(choice, y, m)
    g = purchases_df(start, end)
    render_grocery_report(kind, g, start, end)


def render_grocery_report(kind: str, g: pd.DataFrame, start: str, end: str) -> None:
    if g.empty:
        st.info("No grocery purchases in this period.")
        return
    g = g.copy()
    g["tax_total"] = g["tax_amount"] + g["other_tax"]
    g["dt"] = pd.to_datetime(g["date"])
    if kind == "Weekly grocery report":
        g["Week starting"] = (g["dt"] - pd.to_timedelta(g["dt"].dt.weekday, unit="D")).dt.date
        r = g.groupby("Week starting", as_index=False).agg(Purchases=("id", "size"), **{"Total paid": ("total_paid", "sum"), "Tax paid": ("tax_total", "sum")})
        r = r.sort_values("Week starting")
        r["Change vs previous week"] = r["Total paid"].diff()
        fig = px.bar(r, x="Week starting", y="Total paid", title="Weekly grocery bills")
        show_fig(fig, "grep_week")
        show_table(r.iloc[::-1], money_cols=["Total paid", "Tax paid", "Change vs previous week"], date_cols=["Week starting"])
    elif kind == "Monthly grocery report":
        g["Month"] = g["dt"].dt.strftime("%Y-%m")
        r = g.groupby("Month", as_index=False).agg(Purchases=("id", "size"), **{"Total paid": ("total_paid", "sum"), "Tax paid": ("tax_total", "sum")})
        r["Change vs previous month"] = r["Total paid"].diff()
        fig = px.bar(r, x="Month", y="Total paid", title="Monthly grocery bills")
        show_fig(fig, "grep_month")
        show_table(r.iloc[::-1], money_cols=["Total paid", "Tax paid", "Change vs previous month"])
    elif kind == "Shop-wise expenditure":
        r = g.groupby("shop", as_index=False).agg(Purchases=("id", "size"), **{"Total paid": ("total_paid", "sum"), "Tax paid": ("tax_total", "sum")})
        r["Share %"] = [safe_pct(v, r["Total paid"].sum()) for v in r["Total paid"]]
        r = r.sort_values("Total paid", ascending=False).rename(columns={"shop": "Shop"})
        fig = px.bar(r, x="Shop", y="Total paid", title="Grocery spending by shop")
        show_fig(fig, "grep_shop")
        show_table(r, money_cols=["Total paid", "Tax paid"], pct_cols=["Share %"])
    elif kind == "Item-wise expenditure":
        g["disp_qty"] = g["base_qty"] / g["family"].map(FAMILY_DISPLAY_FACTOR)
        r = g.groupby(["item", "family"], as_index=False).agg(Purchases=("id", "size"), Quantity=("disp_qty", "sum"),
                                                              **{"Total paid": ("total_paid", "sum"), "Tax paid": ("tax_total", "sum")})
        r["Average cost per unit"] = [t / q if q else 0.0 for t, q in zip(r["Total paid"], r["Quantity"])]
        r["Per"] = r["family"].map(FAMILY_LABEL)
        r = r.drop(columns="family").rename(columns={"item": "Product"}).sort_values("Total paid", ascending=False)
        show_table(r, money_cols=["Total paid", "Tax paid", "Average cost per unit"], num_cols=["Quantity"])
    elif kind == "Cheapest shop report":
        comp, _long, index_df = build_comparison("Latest price", None if start.startswith("0000") else start)
        if comp.empty or (comp["Shops compared"] < 2).all():
            st.info("Record the same product at two or more shops to see which is cheapest.")
        else:
            multi = comp[comp["Shops compared"] >= 2]
            show_table(multi.rename(columns={"item": "Product"})[["Product", "Per", "Cheapest shop", "Cheapest price", "Highest price", "Difference", "Difference %"]],
                       money_cols=["Cheapest price", "Highest price", "Difference"], pct_cols=["Difference %"])
            if not index_df.empty:
                st.subheader("Shop price index (100 = always cheapest)")
                show_table(index_df, num_cols=["Price index"])
    elif kind == "Historical price trends":
        h = price_history(None if start.startswith("0000") else start, None if end.startswith("9999") else end)
        items = sorted(h["item"].unique()) if not h.empty else []
        if not items:
            st.info("No price history in this period.")
            return
        item = st.selectbox("Product", items, key="grep_trend_item")
        sel = h[h["item"] == item].copy()
        sel["Per"] = sel["family"].map(FAMILY_LABEL)
        for fam, part in sel.groupby("family"):
            fig = px.line(part, x=pd.to_datetime(part["price_date"]), y="unit_cost", color="shop", markers=True,
                          title=f"{item}: final cost per {FAMILY_LABEL[fam]} (Rs)", labels={"x": "Date", "unit_cost": "Rs"})
            show_fig(fig, f"grep_trend_{fam}")
        show_table(sel[["price_date", "shop", "unit_cost", "unit_cost_before_tax", "Per"]].rename(columns={
            "price_date": "Date", "shop": "Shop", "unit_cost": "Cost incl. tax", "unit_cost_before_tax": "Cost before tax"}).iloc[::-1],
            money_cols=["Cost incl. tax", "Cost before tax"], date_cols=["Date"])
    elif kind == "Potential savings report":
        comp, _l, _i = build_comparison("Latest price", None)
        sv = potential_savings(comp, None if start.startswith("0000") else start, None if end.startswith("9999") else end)
        if sv.empty:
            st.info("Savings can be calculated once the same product has prices from two or more shops.")
        else:
            st.metric("Total potential saving", money(sv["Potential saving"].sum()))
            show_table(sv, money_cols=["Paid", "Cost at cheapest shop", "Potential saving"])
            st.caption("Compares what you paid with what the same quantity would have cost at the shop with the lowest latest price.")
    else:  # Tax paid
        g["Month"] = g["dt"].dt.strftime("%Y-%m")
        by_month = g.groupby("Month", as_index=False).agg(**{"Amount before tax": ("taxable_amount", "sum"), "GST / sales tax": ("tax_amount", "sum"),
                                                             "Other taxes": ("other_tax", "sum"), "Total paid": ("total_paid", "sum")})
        by_rate = g.groupby("tax_rate", as_index=False).agg(**{"Amount before tax": ("taxable_amount", "sum"), "GST / sales tax": ("tax_amount", "sum"),
                                                              "Other taxes": ("other_tax", "sum")}).rename(columns={"tax_rate": "Tax rate %"})
        st.metric("Total tax paid on groceries", money(g["tax_total"].sum()))
        a, b = st.columns(2)
        with a:
            st.subheader("By month")
            show_table(by_month, money_cols=["Amount before tax", "GST / sales tax", "Other taxes", "Total paid"])
        with b:
            st.subheader("By tax rate")
            show_table(by_rate, money_cols=["Amount before tax", "GST / sales tax", "Other taxes"], num_cols=["Tax rate %"])


def grocery_import_export_tab() -> None:
    st.subheader("Export")
    exp = grocery_export_df()
    if exp.empty:
        st.info("No grocery records to export yet.")
    else:
        S(st.download_button, "⬇️ Download all grocery records (CSV)", data=exp.to_csv(index=False).encode("utf-8-sig"),
          file_name=f"grocery_records_{date.today():%Y%m%d}.csv", mime="text/csv", key="g_export")
    template = pd.DataFrame(columns=IMPORT_COLUMNS)
    S(st.download_button, "⬇️ Download blank import template (CSV)", data=template.to_csv(index=False).encode("utf-8-sig"),
      file_name="grocery_import_template.csv", mime="text/csv", key="g_template")
    st.subheader("Import")
    with st.expander("CSV format and rules"):
        st.markdown(
            "**Required columns:** `date` (DD-MM-YYYY), `shop`, `product`, `pack_qty`, `pack_unit`, `qty_bought`, `unit_price` (price of one pack).\n\n"
            "**Optional columns:** `brand`, `category`, `price_includes_tax` (yes/no), `tax_rate` (e.g. 18), `discount` (Rs for the line), "
            "`discount_timing` (before/after), `other_tax`, `total_paid_override`, `payment_method`.\n\n"
            "Units: g, kg, ml, litre, piece, packet, dozen. Every row is validated; rows with errors and duplicates of existing records are skipped. "
            "The file produced by *Download all grocery records* can be re-imported (duplicates are skipped).")
    up = st.file_uploader("Choose a CSV file", type=["csv"], key="g_import_file")
    if up is None:
        return
    try:
        raw = pd.read_csv(io.BytesIO(up.getvalue()), dtype=str, keep_default_na=False, encoding="utf-8-sig")
        valid, report = validate_grocery_import(raw)
    except Exception as exc:
        st.error(f"Could not read the file: {exc}")
        return
    ok_n = int((report["Status"] == "OK").sum())
    st.write(f"**{len(report)} rows read:** {ok_n} ready to import, "
             f"{int((report['Status'] == 'Error').sum())} with errors, {int(report['Status'].str.startswith('Duplicate').sum())} duplicates.")
    show_table(report)
    if ok_n and st.button(f"✅ Import {ok_n} valid row(s)", type="primary", key="g_import_btn"):
        with tx() as conn:
            for rec in valid:
                save_grocery_purchase(conn, rec)
        flash("success", f"{ok_n} grocery purchase(s) imported.")
        st.rerun()


def page_groceries(y: int, m: int) -> None:
    st.title("Groceries and Shop Price Comparison")
    tabs = st.tabs(["➕ Add purchase", "📋 Records", "⚖️ Price comparison", "🛒 Shopping list", "📊 Reports", "📥 Import / Export"])
    with tabs[0]:
        grocery_add_tab()
    with tabs[1]:
        grocery_records_tab(y, m)
    with tabs[2]:
        grocery_comparison_tab()
    with tabs[3]:
        grocery_shopping_list_tab()
    with tabs[4]:
        grocery_reports_tab(y, m)
    with tabs[5]:
        grocery_import_export_tab()


# ---- Recurring bills --------------------------------------------------------------
def bill_form(prefix: str, cats: pd.DataFrame, row: pd.Series | None = None):
    """Shared widgets for adding / editing a bill. Returns the entered values."""
    c1, c2 = st.columns(2)
    name = c1.text_input("Bill / expense name (e.g. Electricity)", value=row["name"] if row is not None else "",
                         key=f"{prefix}_name", max_chars=80)
    names = cats["name"].tolist()
    default_cat = row["category"] if row is not None else UTILITY_CAT
    cat = c2.selectbox("Category", names, index=names.index(default_cat) if default_cat in names else 0, key=f"{prefix}_cat")
    cid = int(cats.loc[cats["name"] == cat, "id"].iloc[0])
    subs = subcategories(cid)
    opts = ["(none)"] + subs["name"].tolist()
    cur_sub = ""
    if row is not None and pd.notna(row["subcategory_id"]):
        m = subs[subs["id"] == int(row["subcategory_id"])]
        cur_sub = m["name"].iloc[0] if not m.empty else ""
    sub = c1.selectbox("Subcategory", opts, index=opts.index(cur_sub) if cur_sub in opts else 0, key=f"{prefix}_sub_{cid}")
    freq = c2.selectbox("Frequency", FREQUENCIES, index=FREQUENCIES.index(row["frequency"]) if row is not None else 1, key=f"{prefix}_freq")
    variable = c1.checkbox("Amount varies each time (e.g. electricity)", value=bool(row["is_variable"]) if row is not None else False,
                           key=f"{prefix}_var")
    amount = c2.number_input("Expected amount (Rs)", min_value=0.0, step=500.0, format="%.2f",
                             value=float(row["amount"]) if row is not None else 0.0, key=f"{prefix}_amt")
    due = c1.date_input("Next due date", value=date.fromisoformat(row["next_due"]) if row is not None else date.today(),
                        format="DD-MM-YYYY", key=f"{prefix}_due")
    notes = c2.text_input("Notes (optional)", value=row["notes"] if row is not None else "", key=f"{prefix}_notes", max_chars=200)
    sub_id = int(subs.loc[subs["name"] == sub, "id"].iloc[0]) if sub != "(none)" else None
    return name, cid, sub_id, amount, variable, freq, due, notes


def page_bills() -> None:
    st.title("Recurring Expenses and Bills")
    tab_due, tab_manage, tab_hist = st.tabs(["🔔 Due and overdue", "⚙️ Add / edit bills", "🧾 Payment history"])
    cats = expense_categories()

    with tab_due:
        bills = bills_df()
        if bills.empty:
            st.info("No recurring bills yet. Add one in the *Add / edit bills* tab.")
        else:
            bill_banner()
            view = bills[["name", "category", "amount", "is_variable", "frequency", "next_due", "status", "last_paid_date"]].copy()
            view["is_variable"] = view["is_variable"].map({1: "Variable", 0: "Fixed"})
            view = view.rename(columns={"name": "Bill", "category": "Category", "amount": "Expected amount", "is_variable": "Amount",
                                        "frequency": "Frequency", "next_due": "Due date", "status": "Status", "last_paid_date": "Last paid"})
            show_table(view, money_cols=["Expected amount"], date_cols=["Due date", "Last paid"])
            st.divider()
            st.subheader("Record a payment")
            st.caption("Bills are never marked as paid automatically. Choose the bill and confirm the payment below.")
            labels = {int(r.id): f"{r.name} - due {fmt_date(r.next_due)} ({r.status})" for r in bills.itertuples()}
            bid = st.selectbox("Bill", list(labels), format_func=labels.get, key="bill_pay_pick")
            row = bills[bills["id"] == bid].iloc[0]
            p1, p2, p3 = st.columns(3)
            paid_on = p1.date_input("Payment date", value=date.today(), format="DD-MM-YYYY", key=f"bill_paid_date_{bid}")
            amt = p2.number_input("Amount paid (Rs)", min_value=0.0, value=float(row["amount"]), step=100.0, format="%.2f", key=f"bill_paid_amt_{bid}")
            method = p3.selectbox("Payment method", PAYMENT_METHODS, key=f"bill_paid_method_{bid}")
            rec_exp = st.checkbox("Also record this payment as an expense", value=True, key=f"bill_paid_exp_{bid}")
            if st.button("✅ Mark as paid", type="primary", key=f"bill_paid_btn_{bid}"):
                if amt <= 0:
                    st.error("Please enter the amount actually paid.")
                else:
                    mark_bill_paid(int(bid), paid_on, amt, method, rec_exp)
                    flash("success", f"Payment of {money(amt)} recorded for {row['name']}. Next due date: "
                                     f"{fmt_date(next_due_date(date.fromisoformat(row['next_due']), row['frequency'], int(row['anchor_day'])))}.")
                    st.rerun()

    with tab_manage:
        st.subheader("Add a recurring bill")
        name, cid, sub_id, amount, variable, freq, due, notes = bill_form(k("bill_new"), cats)
        if S(st.button, "💾 Save bill", type="primary", key=k("bill_new_save")):
            err = valid_text(name, "Bill name", 80)
            if err:
                st.error(err)
            elif not variable and amount <= 0:
                st.error("Enter the expected amount, or tick 'Amount varies each time'.")
            else:
                execute("INSERT INTO recurring_bills(name, category_id, subcategory_id, amount, is_variable, frequency, next_due, anchor_day, notes) "
                        "VALUES (?,?,?,?,?,?,?,?,?)", (name.strip(), cid, sub_id, amount, int(variable), freq, due.isoformat(), due.day, notes.strip()))
                done("bill_new", f"Bill '{name.strip()}' added.")
        allb = bills_df(active_only=False)
        if not allb.empty:
            st.divider()
            st.subheader("Edit or delete a bill")
            labels = {int(r.id): f"{r.name} ({r.frequency}){'' if r.is_active else ' - inactive'}" for r in allb.itertuples()}
            bid = st.selectbox("Choose a bill", list(labels), format_func=labels.get, index=None, placeholder="Select a bill...", key="bill_edit_pick")
            if bid is not None:
                row = allb[allb["id"] == bid].iloc[0]
                name, cid, sub_id, amount, variable, freq, due, notes = bill_form(f"bill_e_{bid}", cats, row)
                active = st.checkbox("Active (untick to stop reminders for this bill)", value=bool(row["is_active"]), key=f"bill_e_active_{bid}")
                b1, b2 = st.columns(2)
                if b1.button("💾 Save changes", type="primary", key=f"bill_e_save_{bid}"):
                    err = valid_text(name, "Bill name", 80)
                    if err:
                        st.error(err)
                    else:
                        execute("UPDATE recurring_bills SET name=?, category_id=?, subcategory_id=?, amount=?, is_variable=?, frequency=?, "
                                "next_due=?, anchor_day=?, notes=?, is_active=? WHERE id=?",
                                (name.strip(), cid, sub_id, amount, int(variable), freq, due.isoformat(), due.day, notes.strip(), int(active), int(bid)))
                        flash("success", "Bill updated.")
                        st.rerun()
                with b2:
                    ok = st.checkbox("Yes, delete this bill and its payment history", key=f"bill_e_ok_{bid}")
                    if st.button("🗑️ Delete bill", key=f"bill_e_del_{bid}"):
                        if ok:
                            execute("DELETE FROM recurring_bills WHERE id=?", (int(bid),))
                            flash("success", "Bill deleted. Expenses already recorded for it were kept.")
                            st.rerun()
                        else:
                            st.error("Tick the confirmation box first.")

    with tab_hist:
        df = query("SELECT p.id, p.paid_date AS Paid, b.name AS Bill, p.due_date AS Due, p.amount AS Amount "
                   "FROM bill_payments p JOIN recurring_bills b ON b.id = p.bill_id ORDER BY p.paid_date DESC, p.id DESC")
        show_table(df.drop(columns="id"), money_cols=["Amount"], date_cols=["Paid", "Due"], empty_msg="No payments recorded yet.")
        csv_download(df.drop(columns="id"), "bill_payments.csv", date_cols=["Paid", "Due"])


# ---- Vehicles -----------------------------------------------------------------
def fuel_efficiency(vehicle_id: int | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fuel cost per km from consecutive fill-ups that have odometer readings.

    Assumes the tank is filled each time, so the fuel bought at a fill-up covers the
    distance driven since the previous fill-up.
    """
    sql = ("SELECT v.name AS vehicle, e.vehicle_id, e.expense_date, e.amount, e.fuel_litres, e.odometer "
           "FROM vehicle_expenses e JOIN vehicles v ON v.id = e.vehicle_id "
           "WHERE e.expense_type = 'Fuel' AND e.odometer IS NOT NULL AND e.fuel_litres > 0")
    params: tuple = ()
    if vehicle_id:
        sql += " AND e.vehicle_id = ?"
        params = (vehicle_id,)
    df = query(sql + " ORDER BY e.vehicle_id, e.odometer", params)
    rows = []
    for _vid, part in df.groupby("vehicle_id"):
        part = part.reset_index(drop=True)
        for i in range(1, len(part)):
            dist = part.loc[i, "odometer"] - part.loc[i - 1, "odometer"]
            if dist > 0:
                rows.append({"Vehicle": part.loc[i, "vehicle"], "Date": part.loc[i, "expense_date"], "Distance (km)": dist,
                             "Litres": part.loc[i, "fuel_litres"], "Fuel cost": part.loc[i, "amount"],
                             "km per litre": dist / part.loc[i, "fuel_litres"], "Cost per km": part.loc[i, "amount"] / dist})
    detail = pd.DataFrame(rows)
    if detail.empty:
        return detail, detail
    summ = detail.groupby("Vehicle", as_index=False).agg(**{"Distance (km)": ("Distance (km)", "sum"), "Litres": ("Litres", "sum"),
                                                          "Fuel cost": ("Fuel cost", "sum"), "Fill-ups": ("Date", "size")})
    summ["Average km per litre"] = [d / l if l else 0.0 for d, l in zip(summ["Distance (km)"], summ["Litres"])]
    summ["Average fuel cost per km"] = [c / d if d else 0.0 for c, d in zip(summ["Fuel cost"], summ["Distance (km)"])]
    return summ, detail


def page_vehicles(y: int, m: int) -> None:
    st.title("Vehicle Expenses")
    tab_add, tab_rec, tab_sum, tab_veh = st.tabs(["➕ Add entry", "📋 Records", "📊 Summary", "🚗 My vehicles"])
    vehicles = query("SELECT id, name, kind, reg_no FROM vehicles WHERE is_active = 1 ORDER BY name")

    with tab_veh:
        a, b, c = st.columns(3)
        vname = a.text_input("Vehicle name (e.g. Honda Civic)", key=k("veh_name"), max_chars=60)
        vreg = b.text_input("Registration number (optional)", key=k("veh_reg"), max_chars=20)
        vkind = c.selectbox("Type", ["Car", "Other vehicle"], key=k("veh_kind"))
        if S(st.button, "Add vehicle", type="primary", key=k("veh_add")):
            err = valid_text(vname, "Vehicle name", 60)
            if err:
                st.error(err)
            elif vname.strip().lower() in [n.lower() for n in vehicles["name"]]:
                st.error("A vehicle with this name already exists.")
            else:
                execute("INSERT INTO vehicles(name, reg_no, kind) VALUES (?,?,?)", (vname.strip(), vreg.strip(), vkind))
                done("vehicle", f"Vehicle '{vname.strip()}' added.")
        show_table(vehicles.rename(columns={"name": "Vehicle", "kind": "Type", "reg_no": "Registration"}).drop(columns="id"))

    with tab_add:
        if vehicles.empty:
            st.info("Add your vehicle first in the *My vehicles* tab.")
        else:
            c1, c2 = st.columns(2)
            vid, vn = pick(vehicles, "Vehicle", k("ve_veh"))
            kind = vehicles.loc[vehicles["id"] == vid, "kind"].iloc[0]
            d = c2.date_input("Date", value=date.today(), format="DD-MM-YYYY", key=k("ve_date"))
            etype = c1.selectbox("Type of expense", list(VEHICLE_EXPENSE_TYPES), key=k("ve_type"))
            litres = price_l = 0.0
            if etype == "Fuel":
                litres = c2.number_input("Fuel quantity (litres)", min_value=0.0, step=1.0, format="%.2f", key=k("ve_litres"))
                price_l = c1.number_input("Fuel price per litre (Rs)", min_value=0.0, step=1.0, format="%.2f", key=k("ve_pl"))
                amount = round(litres * price_l, 2)
                c2.metric("Total fuel cost", money(amount))
            else:
                amount = c2.number_input("Amount (Rs)", min_value=0.0, step=100.0, format="%.2f", key=k("ve_amt"))
            odo = c1.number_input("Odometer reading (km, optional)", min_value=0.0, step=1.0, format="%.0f", key=k("ve_odo"))
            vendor = c2.text_input("Vendor / station / workshop", key=k("ve_vendor"), max_chars=100)
            desc = st.text_input("Description (optional)", key=k("ve_desc"), max_chars=200)
            allow = dup_checkbox("vehicle")
            if S(st.button, "💾 Save vehicle expense", type="primary", key=k("ve_save")):
                problems = []
                if amount <= 0:
                    problems.append("Please enter a quantity and price (fuel) or an amount.")
                if odo > 0:
                    prev = scalar("SELECT MAX(odometer) FROM vehicle_expenses WHERE vehicle_id=? AND expense_date<=? AND odometer IS NOT NULL",
                                  (vid, d.isoformat()), default=None)
                    if prev is not None and odo < float(prev):
                        problems.append(f"The odometer ({odo:,.0f} km) is lower than an earlier reading ({float(prev):,.0f} km).")
                for p in problems:
                    st.error(p)
                if not problems:
                    dup = scalar("SELECT COUNT(*) FROM vehicle_expenses WHERE vehicle_id=? AND expense_date=? AND expense_type=? AND ABS(amount-?)<0.005",
                                 (vid, d.isoformat(), etype, amount)) > 0
                    if dup_gate("vehicle", dup, allow):
                        sub_name = VEHICLE_EXPENSE_TYPES[etype] or ("Car fuel" if kind == "Car" else "Other vehicle fuel")
                        with tx() as conn:
                            cat_id = get_or_create_category(conn, "expense_categories", VEHICLE_CAT)
                            sub_id = get_or_create_subcategory(conn, cat_id, sub_name)
                            cur = conn.execute(
                                "INSERT INTO vehicle_expenses(vehicle_id, expense_date, expense_type, amount, fuel_litres, fuel_price, odometer, vendor, description) "
                                "VALUES (?,?,?,?,?,?,?,?,?)",
                                (vid, d.isoformat(), etype, amount, litres or None, price_l or None, odo or None, vendor.strip(), desc.strip()))
                            vx = cur.lastrowid
                            exp_id = conn.execute(
                                "INSERT INTO expenses(expense_date, category_id, subcategory_id, amount, payment_method, vendor, description, source, source_id) "
                                "VALUES (?,?,?,?,?,?,?,?,?)",
                                (d.isoformat(), cat_id, sub_id, amount, "Cash", vendor.strip(), f"{vn} - {etype}" + (f": {desc.strip()}" if desc.strip() else ""),
                                 "vehicle", vx)).lastrowid
                            conn.execute("UPDATE vehicle_expenses SET expense_id=? WHERE id=?", (exp_id, vx))
                        done("vehicle", f"{etype} expense of {money(amount)} saved for {vn}.")

    with tab_rec:
        choice = period_choice("ve_period")
        start, end = period_bounds(choice, y, m)
        df = query("SELECT e.id, e.expense_date AS Date, v.name AS Vehicle, e.expense_type AS Type, e.amount AS Amount, "
                   "e.fuel_litres AS Litres, e.fuel_price AS \"Price per litre\", e.odometer AS Odometer, e.vendor AS Vendor, "
                   "e.description AS Description FROM vehicle_expenses e JOIN vehicles v ON v.id = e.vehicle_id "
                   "WHERE e.expense_date BETWEEN ? AND ? ORDER BY e.expense_date DESC, e.id DESC", (start, end))
        st.metric("Total vehicle expenses shown", money(df["Amount"].sum() if not df.empty else 0))
        show_table(df.drop(columns="id"), money_cols=["Amount", "Price per litre"], date_cols=["Date"], num_cols=["Litres"],
                   empty_msg="No vehicle expenses for this selection.")
        csv_download(df.drop(columns="id"), "vehicle_expenses.csv", date_cols=["Date"])
        if not df.empty:
            st.divider()
            labels = {int(r.id): f"{fmt_date(r.Date)} | {r.Vehicle} | {r.Type} | {money(r.Amount)}" for r in df.itertuples()}
            rid = st.selectbox("Select an entry to delete", list(labels), format_func=labels.get, index=None, placeholder="Select...", key="ve_del_pick")
            ok = st.checkbox("Yes, permanently delete this entry (its expense record is removed too)", key="ve_del_ok")
            if st.button("🗑️ Delete entry", key="ve_del_btn"):
                if rid is None:
                    st.error("Select an entry first.")
                elif not ok:
                    st.error("Tick the confirmation box first.")
                else:
                    with tx() as conn:
                        row = conn.execute("SELECT expense_id FROM vehicle_expenses WHERE id=?", (int(rid),)).fetchone()
                        conn.execute("DELETE FROM vehicle_expenses WHERE id=?", (int(rid),))
                        if row and row[0]:
                            conn.execute("DELETE FROM expenses WHERE id=?", (row[0],))
                    flash("success", "Vehicle expense deleted.")
                    st.rerun()
            st.caption("To correct an entry, delete it and enter it again.")

    with tab_sum:
        names = ["All vehicles"] + vehicles["name"].tolist()
        sel = st.selectbox("Vehicle", names, key="ve_sum_veh")
        vid = None if sel == "All vehicles" else int(vehicles.loc[vehicles["name"] == sel, "id"].iloc[0])
        sql = ("SELECT e.expense_date AS d, v.name AS Vehicle, e.expense_type AS Type, e.amount AS Amount FROM vehicle_expenses e "
               "JOIN vehicles v ON v.id = e.vehicle_id WHERE e.expense_date BETWEEN ? AND ?")
        args = list(year_range(y))
        if vid:
            sql += " AND e.vehicle_id = ?"
            args.append(vid)
        df = query(sql, tuple(args))
        if df.empty:
            st.info(f"No vehicle expenses recorded in {y}.")
        else:
            df["Month"] = pd.to_datetime(df["d"]).dt.month
            a, b = st.columns(2)
            with a:
                st.subheader(f"{MONTH_NAMES[m - 1]} {y}")
                mm = df[df["Month"] == m].groupby("Type", as_index=False)["Amount"].sum()
                st.metric("Monthly total", money(mm["Amount"].sum()))
                show_table(mm.sort_values("Amount", ascending=False), money_cols=["Amount"], empty_msg="Nothing this month.")
            with b:
                st.subheader(f"Year {y}")
                yy = df.groupby("Type", as_index=False)["Amount"].sum()
                st.metric("Annual total", money(yy["Amount"].sum()))
                show_table(yy.sort_values("Amount", ascending=False), money_cols=["Amount"])
            mon = df.groupby(["Month", "Type"], as_index=False)["Amount"].sum()
            mon["Month"] = mon["Month"].map(lambda x: calendar.month_abbr[x])
            fig = px.bar(mon, x="Month", y="Amount", color="Type", title=f"Vehicle expenses by month, {y}",
                         category_orders={"Month": list(calendar.month_abbr)[1:]})
            show_fig(fig, "veh_sum_chart")
        st.subheader("Fuel cost per kilometre")
        summ, detail = fuel_efficiency(vid)
        if summ.empty:
            st.info("Record at least two fuel fill-ups with odometer readings to see the average fuel cost per kilometre.")
        else:
            show_table(summ, money_cols=["Fuel cost", "Average fuel cost per km"], num_cols=["Distance (km)", "Litres", "Average km per litre"])
            with st.expander("Per fill-up details"):
                show_table(detail, money_cols=["Fuel cost", "Cost per km"], date_cols=["Date"], num_cols=["Distance (km)", "Litres", "km per litre"])
            st.caption("Calculated between consecutive fill-ups, assuming the tank is filled each time. The first fill-up has no earlier reading, so it is not counted.")


# ---- Reports --------------------------------------------------------------------
REPORTS = [
    "Income statement", "Expenditure statement", "Annual income and expenditure statement", "Category-wise expenditure",
    "Subcategory-wise expenditure", "Shop-wise grocery expenditure", "Grocery price comparison", "Tax expenditure report",
    "Budget vs actual", "Monthly savings report", "Recurring expense report", "Vehicle expense report",
]
FREQ_PER_YEAR = {"Weekly": 52, "Monthly": 12, "Quarterly": 4, "Annually": 1}


def annual_statement(year: int) -> pd.DataFrame:
    inc = query("SELECT CAST(substr(income_date,6,2) AS INTEGER) AS m, SUM(amount) AS v FROM income WHERE income_date BETWEEN ? AND ? GROUP BY m", year_range(year))
    exp = query("SELECT CAST(substr(expense_date,6,2) AS INTEGER) AS m, SUM(amount) AS v FROM expenses WHERE expense_date BETWEEN ? AND ? GROUP BY m", year_range(year))
    i, e = dict(zip(inc["m"], inc["v"])), dict(zip(exp["m"], exp["v"]))
    rows = [{"Month": MONTH_NAMES[mm - 1], "Income": float(i.get(mm, 0)), "Expenditure": float(e.get(mm, 0))} for mm in range(1, 13)]
    df = pd.DataFrame(rows)
    df["Savings"] = df["Income"] - df["Expenditure"]
    df["Savings rate %"] = [safe_pct(s, v) for s, v in zip(df["Savings"], df["Income"])]
    df["Cumulative savings"] = df["Savings"].cumsum()
    return df


def page_reports(y: int, m: int) -> None:
    st.title("Reports and Analysis")
    c1, c2, c3, c4, c5 = st.columns([2.2, 1, 1.3, 1.6, 1.4])
    report = c1.selectbox("Report", REPORTS, key="rep_kind")
    year = int(c2.number_input("Year", min_value=2000, max_value=2100, value=int(y), step=1, key="rep_year"))
    month_opts = ["Whole year"] + MONTH_NAMES
    month_sel = c3.selectbox("Month", month_opts, index=m, key="rep_month")
    cats = expense_categories()
    cat_sel = c4.selectbox("Category", ["All categories"] + cats["name"].tolist(), key="rep_cat")
    shop_sel = c5.selectbox("Shop", ["All shops"] + shops_df()["name"].tolist(), key="rep_shop")
    mon = None if month_sel == "Whole year" else month_opts.index(month_sel)
    start, end = (year_range(year) if mon is None else month_range(year, mon))
    label = f"{year}" if mon is None else f"{MONTH_NAMES[mon - 1]} {year}"
    st.subheader(f"{report} - {label}")
    cat_clause, cat_args = ("", ()) if cat_sel == "All categories" else (" AND c.name = ?", (cat_sel,))

    if report == "Income statement":
        df = query("SELECT i.income_date AS Date, c.name AS Source, i.amount AS Amount, i.description AS Description FROM income i "
                   "JOIN income_categories c ON c.id = i.category_id WHERE i.income_date BETWEEN ? AND ? ORDER BY i.income_date", (start, end))
        if df.empty:
            st.info("No income recorded in this period.")
            return
        summ = df.groupby("Source", as_index=False)["Amount"].sum().sort_values("Amount", ascending=False)
        summ["Share %"] = [safe_pct(v, summ["Amount"].sum()) for v in summ["Amount"]]
        st.metric("Total income", money(df["Amount"].sum()))
        show_table(summ, money_cols=["Amount"], pct_cols=["Share %"])
        with st.expander("All income entries"):
            show_table(df, money_cols=["Amount"], date_cols=["Date"])
        csv_download(summ, f"income_statement_{label.replace(' ', '_')}.csv")
    elif report in ("Expenditure statement", "Category-wise expenditure", "Subcategory-wise expenditure"):
        df = query("SELECT e.expense_date AS Date, c.name AS Category, COALESCE(s.name, '(none)') AS Subcategory, e.amount AS Amount, "
                   "e.vendor AS Vendor, e.description AS Description FROM expenses e JOIN expense_categories c ON c.id = e.category_id "
                   "LEFT JOIN subcategories s ON s.id = e.subcategory_id WHERE e.expense_date BETWEEN ? AND ?" + cat_clause +
                   " ORDER BY e.expense_date", (start, end) + cat_args)
        if df.empty:
            st.info("No expenses recorded for this selection.")
            return
        st.metric("Total expenditure", money(df["Amount"].sum()))
        keys = ["Category", "Subcategory"] if report != "Category-wise expenditure" else ["Category"]
        summ = df.groupby(keys, as_index=False)["Amount"].sum().sort_values("Amount", ascending=False)
        summ["Share %"] = [safe_pct(v, summ["Amount"].sum()) for v in summ["Amount"]]
        if report == "Category-wise expenditure":
            fig = px.bar(summ.sort_values("Amount"), x="Amount", y="Category", orientation="h", title="Expenditure by category",
                         color_discrete_sequence=["#2D7FF9"])
            show_fig(fig, "rep_cat_chart")
        show_table(summ, money_cols=["Amount"], pct_cols=["Share %"])
        csv_download(summ, f"{report.lower().replace(' ', '_')}_{label.replace(' ', '_')}.csv")
        if report == "Expenditure statement":
            with st.expander("All expense entries"):
                show_table(df, money_cols=["Amount"], date_cols=["Date"])
    elif report in ("Annual income and expenditure statement", "Monthly savings report"):
        df = annual_statement(year)
        if df[["Income", "Expenditure"]].sum().sum() == 0:
            st.info(f"Nothing recorded in {year}.")
            return
        total = {"Month": "TOTAL", "Income": df["Income"].sum(), "Expenditure": df["Expenditure"].sum(), "Savings": df["Savings"].sum(),
                 "Savings rate %": safe_pct(df["Savings"].sum(), df["Income"].sum()), "Cumulative savings": df["Savings"].sum()}
        if report == "Monthly savings report":
            fig = px.bar(df, x="Month", y="Savings", title=f"Monthly savings, {year}", color=df["Savings"] >= 0,
                         color_discrete_map={True: "#2E9E6B", False: "#E4572E"})
            fig.update_layout(showlegend=False)
            show_fig(fig, "rep_sav_chart")
        out = pd.concat([df, pd.DataFrame([total])], ignore_index=True)
        show_table(out, money_cols=["Income", "Expenditure", "Savings", "Cumulative savings"], pct_cols=["Savings rate %"])
        csv_download(out, f"{report.lower().replace(' ', '_')}_{year}.csv")
    elif report in ("Shop-wise grocery expenditure", "Tax expenditure report"):
        g = purchases_df(start, end)
        if shop_sel != "All shops":
            g = g[g["shop"] == shop_sel]
        render_grocery_report("Shop-wise expenditure" if report.startswith("Shop") else "Tax paid on groceries", g, start, end)
    elif report == "Grocery price comparison":
        basis = st.selectbox("Compare using", list(BASIS_COLUMN), key="rep_basis")
        comp, _long, index_df = build_comparison(basis, start)
        if comp.empty:
            st.info("No grocery prices recorded in this period.")
            return
        fixed = {"product_id", "item", "family", "Shops compared", "Cheapest shop", "Cheapest price", "Highest price", "Difference", "Difference %", "Per"}
        shop_cols = [c for c in comp.columns if c not in fixed]
        if shop_sel != "All shops" and shop_sel in shop_cols:
            comp = comp[comp[shop_sel].notna()]
        disp = comp.rename(columns={"item": "Product"})[["Product", "Per"] + shop_cols + ["Cheapest shop", "Cheapest price", "Highest price", "Difference", "Difference %", "Shops compared"]]
        show_table(disp, money_cols=shop_cols + ["Cheapest price", "Highest price", "Difference"], pct_cols=["Difference %"])
        csv_download(disp, f"grocery_price_comparison_{label.replace(' ', '_')}.csv")
        if not index_df.empty:
            st.subheader("Shop price index (100 = always cheapest)")
            show_table(index_df, num_cols=["Price index"])
    elif report == "Budget vs actual":
        if mon is not None:
            eb = effective_budgets(year, mon)
        else:
            parts = [effective_budgets(year, mm) for mm in range(1, 13)]
            parts = [p for p in parts if not p.empty]
            eb = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
            if not eb.empty:
                eb = eb.groupby("Category", as_index=False)[["Budget", "Carry-forward", "Allocation", "Actual", "Remaining"]].sum()
                eb["Used %"] = [safe_pct(a, b) for a, b in zip(eb["Actual"], eb["Allocation"])]
                eb["Status"] = ["Exceeded" if a > b + 1e-9 else "Within budget" if b > 0 else "No budget set" for a, b in zip(eb["Actual"], eb["Allocation"])]
        if cat_sel != "All categories" and not eb.empty:
            eb = eb[eb["Category"] == cat_sel]
        if eb.empty:
            st.info("No budget or spending for this selection. Set budgets in the Budget section.")
            return
        out = eb.drop(columns=[c for c in ("category_id", "carry_flag") if c in eb.columns])
        show_table(out, money_cols=["Budget", "Carry-forward", "Allocation", "Actual", "Remaining"], pct_cols=["Used %"])
        csv_download(out, f"budget_vs_actual_{label.replace(' ', '_')}.csv")
    elif report == "Recurring expense report":
        pay = query("SELECT p.paid_date AS Paid, b.name AS Bill, b.frequency AS Frequency, p.due_date AS Due, p.amount AS Amount "
                    "FROM bill_payments p JOIN recurring_bills b ON b.id = p.bill_id WHERE p.paid_date BETWEEN ? AND ? ORDER BY p.paid_date", (start, end))
        st.metric("Recurring payments made in this period", money(pay["Amount"].sum() if not pay.empty else 0))
        show_table(pay, money_cols=["Amount"], date_cols=["Paid", "Due"], empty_msg="No recurring payments were recorded in this period.")
        csv_download(pay, f"recurring_payments_{label.replace(' ', '_')}.csv", date_cols=["Paid", "Due"])
        sched = bills_df(active_only=False)
        if not sched.empty:
            st.subheader("Bill schedule and estimated yearly cost")
            sched = sched.assign(**{"Estimated yearly cost": [a * FREQ_PER_YEAR[f] for a, f in zip(sched["amount"], sched["frequency"])]})
            show_table(sched[["name", "category", "frequency", "amount", "Estimated yearly cost", "next_due", "status"]].rename(columns={
                "name": "Bill", "category": "Category", "frequency": "Frequency", "amount": "Expected amount", "next_due": "Next due", "status": "Status"}),
                money_cols=["Expected amount", "Estimated yearly cost"], date_cols=["Next due"])
    else:  # Vehicle expense report
        df = query("SELECT e.expense_date AS Date, v.name AS Vehicle, e.expense_type AS Type, e.amount AS Amount, e.fuel_litres AS Litres, "
                   "e.odometer AS Odometer, e.vendor AS Vendor FROM vehicle_expenses e JOIN vehicles v ON v.id = e.vehicle_id "
                   "WHERE e.expense_date BETWEEN ? AND ? ORDER BY e.expense_date", (start, end))
        if df.empty:
            st.info("No vehicle expenses in this period.")
            return
        st.metric("Total vehicle expenses", money(df["Amount"].sum()))
        summ = df.pivot_table(index="Type", columns="Vehicle", values="Amount", aggfunc="sum", fill_value=0.0, margins=True, margins_name="Total").reset_index()
        show_table(summ, money_cols=[c for c in summ.columns if c != "Type"])
        with st.expander("All entries"):
            show_table(df, money_cols=["Amount"], date_cols=["Date"], num_cols=["Litres", "Odometer"])
        csv_download(df, f"vehicle_expenses_{label.replace(' ', '_')}.csv", date_cols=["Date"])


# ---- AI assistant (Groq) -----------------------------------------------------------
def groq_api_key() -> str:
    try:
        key = st.secrets.get("GROQ_API_KEY", "")
    except Exception:  # no secrets file present
        key = ""
    return (key or os.environ.get("GROQ_API_KEY", "")).strip()


def groq_model() -> str:
    saved = get_setting("groq_model", "").strip()
    if saved:
        return saved
    try:
        secret = st.secrets.get("GROQ_MODEL", "")
    except Exception:
        secret = ""
    return (secret or os.environ.get("GROQ_MODEL", "") or DEFAULT_GROQ_MODEL).strip()


def call_groq(messages: list[dict], model: str, key: str) -> str:
    try:
        resp = requests.post(
            GROQ_URL, timeout=60,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": 0.2, "max_tokens": 1400})
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not reach Groq. Check your internet connection. ({exc.__class__.__name__})") from exc
    if resp.status_code == 200:
        return resp.json()["choices"][0]["message"]["content"]
    try:
        detail = resp.json().get("error", {}).get("message", "")
    except ValueError:
        detail = ""
    hints = {401: "The API key was rejected. Check GROQ_API_KEY.",
             404: f"The model '{model}' was not found. Change the model name in Settings.",
             429: "Groq's free usage limit was reached. Wait a minute and try again, or choose a smaller model in Settings.",
             413: "The data summary is too large for this model. Choose another model in Settings."}
    raise RuntimeError(f"Groq error {resp.status_code}. {hints.get(resp.status_code, '')} {detail}".strip())


def fmt_amounts(df: pd.DataFrame, label_col: str, value_col: str, limit: int = 12) -> str:
    if df.empty:
        return "none"
    return "; ".join(f"{r[label_col]} {r[value_col]:,.0f}" for _, r in df.head(limit).iterrows())


def build_ai_context(y: int, m: int) -> str:
    """Plain-text summary of the user's recorded data (the only data the AI receives)."""
    s = month_summary(y, m)
    start, end = month_range(y, m)
    L = [f"Currency: Pakistani Rupees (Rs). Today: {date.today():%d-%m-%Y}. Selected month: {MONTH_NAMES[m - 1]} {y}.",
         f"SELECTED MONTH: income {s['income']:,.0f}; expenditure {s['expense']:,.0f}; savings {s['savings']:,.0f} "
         f"({s['savings_rate']:.1f}% of income); total budget {s['budget']:,.0f}; budget used {s['utilisation']:.1f}%; "
         f"groceries {s['grocery']:,.0f}; utilities {s['utility']:,.0f}; other {s['other']:,.0f}."]
    inc = query("SELECT c.name AS n, SUM(i.amount) AS v FROM income i JOIN income_categories c ON c.id=i.category_id "
                "WHERE i.income_date BETWEEN ? AND ? GROUP BY c.name ORDER BY v DESC", (start, end))
    L.append("Income by source: " + fmt_amounts(inc, "n", "v"))
    cat = query("SELECT c.name AS n, SUM(e.amount) AS v FROM expenses e JOIN expense_categories c ON c.id=e.category_id "
                "WHERE e.expense_date BETWEEN ? AND ? GROUP BY c.name ORDER BY v DESC", (start, end))
    L.append("Expenses by category: " + fmt_amounts(cat, "n", "v"))
    sub = query("SELECT COALESCE(s.name,'(none)') AS n, SUM(e.amount) AS v FROM expenses e LEFT JOIN subcategories s ON s.id=e.subcategory_id "
                "WHERE e.expense_date BETWEEN ? AND ? GROUP BY n ORDER BY v DESC", (start, end))
    L.append("Top subcategories: " + fmt_amounts(sub, "n", "v", 10))
    bd = s["budget_df"]
    if not bd.empty:
        L.append("Budget vs actual: " + "; ".join(f"{r.Category} budget {r.Allocation:,.0f} actual {r.Actual:,.0f} ({r.Status})" for r in bd.itertuples()))
    top = query("SELECT e.expense_date AS d, c.name AS c, e.vendor AS v, e.description AS t, e.amount AS a FROM expenses e "
                "JOIN expense_categories c ON c.id=e.category_id WHERE e.expense_date BETWEEN ? AND ? ORDER BY e.amount DESC LIMIT 10", (start, end))
    L.append("Ten largest expenses: " + "; ".join(f"{fmt_date(r.d)} {r.c} {r.v} {r.t} {r.a:,.0f}" for r in top.itertuples()))
    tr = monthly_trend(y, m, 12)
    L.append("LAST 12 MONTHS (income / expenditure / savings / groceries): " + "; ".join(
        f"{r.Month}: {r.Income:,.0f} / {r.Expenditure:,.0f} / {r.Savings:,.0f} / {r.Grocery:,.0f}" for r in tr.itertuples()))
    months = month_list(y, m, 12)
    pv = query("SELECT substr(e.expense_date,1,7) AS ym, c.name AS n, SUM(e.amount) AS v FROM expenses e JOIN expense_categories c ON c.id=e.category_id "
               "WHERE e.expense_date BETWEEN ? AND ? GROUP BY ym, n", (month_range(*months[0])[0], end))
    if not pv.empty:
        piv = pv.pivot_table(index="n", columns="ym", values="v", aggfunc="sum", fill_value=0.0)
        piv["tot"] = piv.sum(axis=1)
        L.append("Category spending by month (YYYY-MM): " + " | ".join(
            f"{n}: " + ", ".join(f"{c}={piv.loc[n, c]:,.0f}" for c in piv.columns if c != "tot" and piv.loc[n, c] > 0)
            for n in piv.sort_values("tot", ascending=False).index[:12]))
    g = purchases_df(month_range(*month_list(y, m, 6)[0])[0], end)
    if not g.empty:
        shop_tot = g.groupby("shop", as_index=False)["total_paid"].sum().sort_values("total_paid", ascending=False)
        L.append("Grocery spending by shop (last 6 months): " + fmt_amounts(shop_tot, "shop", "total_paid"))
        L.append(f"Grocery tax paid (last 6 months): {(g['tax_amount'] + g['other_tax']).sum():,.0f}")
        comp, _long, idx = build_comparison("Latest price", month_range(*month_list(y, m, 6)[0])[0])
        if not idx.empty:
            L.append("Shop price index (100 = cheapest, based on recorded prices per kg/litre/piece): " + "; ".join(
                f"{r['Shop']} {r['Price index']:.0f} (cheapest for {r['Times cheapest']} products)" for _, r in idx.iterrows()))
        sv = potential_savings(comp, month_range(*month_list(y, m, 6)[0])[0], None)
        if not sv.empty:
            L.append(f"Potential grocery saving by buying at cheapest recorded shop (last 6 months): {sv['Potential saving'].sum():,.0f}. Biggest: " +
                     "; ".join(f"{r['Product']} bought at {r['Bought at']} but cheapest at {r['Cheapest shop']}, saving {r['Potential saving']:,.0f}" for _, r in sv.head(5).iterrows()))
    veh = query("SELECT expense_type AS n, SUM(amount) AS v FROM vehicle_expenses WHERE expense_date BETWEEN ? AND ? GROUP BY n ORDER BY v DESC", (start, end))
    if not veh.empty:
        L.append("Vehicle expenses this month: " + fmt_amounts(veh, "n", "v"))
    summ, _d = fuel_efficiency(None)
    if not summ.empty:
        L.append("Fuel: " + "; ".join(f"{r['Vehicle']} average cost per km {r['Average fuel cost per km']:,.2f}, {r['Average km per litre']:.1f} km/litre" for _, r in summ.iterrows()))
    bills = bills_df()
    if not bills.empty:
        L.append("Bills: " + "; ".join(f"{r.name} {r.amount:,.0f} {r.status}" for r in bills.itertuples()))
    return "\n".join(L)[:14000]


AI_TASKS = {
    "📝 Summarise this month's spending": "Summarise my spending for the selected month in a short, clear way. Mention the biggest categories and how it compares with the previous month.",
    "🔎 Find unusually high expenses": "Identify unusually high expenses in the selected month, comparing with the usual level in earlier months and listing the specific transactions.",
    "⚠️ Where am I overspending?": "Identify categories where I am overspending, using the budget figures and the previous months' pattern.",
    "💡 Suggest ways to save": "Suggest practical, realistic ways to save money next month, based only on the data given. Give estimated amounts where the data supports it.",
    "🛒 Analyse grocery shopping": "Analyse my grocery shopping patterns: spending trend, shops used, tax paid, and any notable items.",
    "🏬 Savings by changing shops": "Based on the recorded shop price index and potential savings, tell me where I could save by changing shops. Say clearly if there is not enough price data.",
    "📊 Compare with previous months": "Compare the selected month with the previous months for income, expenditure, savings and groceries, and describe the trend.",
    "✅ Monthly financial assessment": "Give a simple monthly financial assessment: what went well, what needs attention, and three suggested actions.",
}
AI_SYSTEM = ("You are a careful personal-finance assistant for a household in Pakistan. Use ONLY the data supplied in the user's message; "
             "every number you quote must come from it. If the data does not contain the answer, say so plainly instead of guessing. "
             "All amounts are Pakistani Rupees; write them as 'Rs 12,345'. Keep answers concise and use short bullet points. "
             "You are not a licensed financial adviser.")


def page_ai(y: int, m: int) -> None:
    st.title("AI Financial Assistant")
    key = groq_api_key()
    if not key:
        st.info("The AI assistant is switched off because no Groq API key was found. Everything else in the app works normally. "
                "To enable it, add `GROQ_API_KEY` to `.streamlit/secrets.toml` (local) or to the app's *Secrets* (Streamlit Cloud). See the README.")
        return
    model = groq_model()
    st.caption(f"Model: **{model}** (change in Settings).  Nothing is sent to Groq until you press a button below. "
               "Only a text summary of your recorded figures is sent, never your API key or the database file.")
    context = build_ai_context(y, m)
    with st.expander("See exactly what data will be sent to the AI"):
        st.text(context)

    def run(prompt: str) -> None:
        with st.spinner("Asking the AI assistant..."):
            try:
                answer = call_groq([{"role": "system", "content": AI_SYSTEM},
                                    {"role": "user", "content": f"MY RECORDED DATA\n{context}\n\nREQUEST\n{prompt}"}], model, key)
                st.session_state["ai_answer"] = (prompt, answer)
            except RuntimeError as exc:
                st.session_state.pop("ai_answer", None)
                st.error(str(exc))

    st.subheader("Quick analyses")
    cols = st.columns(2)
    for i, (label, prompt) in enumerate(AI_TASKS.items()):
        if S(cols[i % 2].button, label, key=f"ai_task_{i}"):
            run(prompt)
    st.subheader("Ask a question about your data")
    st.caption("Examples: Where did most of my money go this month?  How much did I spend on groceries in November?  Which shop has the lowest prices?")
    q = st.text_area("Your question", key="ai_question", height=90, max_chars=500)
    if S(st.button, "Ask the AI", type="primary", key="ai_ask"):
        if len(q.strip()) < 5:
            st.error("Please type a question first.")
        else:
            run(q.strip())
    if "ai_answer" in st.session_state:
        prompt, answer = st.session_state["ai_answer"]
        st.divider()
        st.markdown(f"**Question:** {prompt}")
        st.markdown(answer)
        st.caption("AI-generated text can contain mistakes. Please check important figures against your reports.")


# ---- Backup and data ------------------------------------------------------------
def mark_backup_downloaded() -> None:
    set_setting("last_backup_download", datetime.now().isoformat(timespec="seconds"))


def import_simple_csv(kind: str, up) -> None:
    """Validate and import income or expense records from CSV."""
    try:
        raw = pd.read_csv(io.BytesIO(up.getvalue()), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except Exception as exc:
        st.error(f"Could not read the file: {exc}")
        return
    raw.columns = [str(c).strip().lower().replace(" ", "_") for c in raw.columns]
    required = ["date", "category", "amount"]
    missing = [c for c in required if c not in raw.columns]
    if missing:
        st.error("Missing required column(s): " + ", ".join(missing))
        return
    create = st.checkbox("Create categories that do not exist yet", key=f"imp_create_{kind}")
    if kind == "income":
        existing = {n.lower() for n in income_categories()["name"]}
        dupes = {(r[0], r[1].lower(), round(r[2], 2), r[3].strip().lower()) for r in query(
            "SELECT i.income_date, c.name, i.amount, i.description FROM income i JOIN income_categories c ON c.id=i.category_id").itertuples(index=False)}
    else:
        existing = {n.lower() for n in expense_categories()["name"]}
        dupes = {(r[0], r[1].lower(), round(r[2], 2), r[3].strip().lower(), r[4].strip().lower()) for r in query(
            "SELECT e.expense_date, c.name, e.amount, e.vendor, e.description FROM expenses e JOIN expense_categories c ON c.id=e.category_id").itertuples(index=False)}
    good, report = [], []
    for i, row in enumerate(raw.to_dict("records"), start=2):
        problems = []
        d = parse_date_flexible(row.get("date", ""))
        if d is None:
            problems.append("invalid date (use DD-MM-YYYY)")
        elif d > date.today() + timedelta(days=1):
            problems.append("date is in the future")
        amount = num(row.get("amount"), None)
        if amount is None or amount <= 0:
            problems.append("amount must be a number greater than zero")
        cat = str(row.get("category", "")).strip()
        if not cat:
            problems.append("category is empty")
        elif cat.lower() not in existing and not create:
            problems.append(f"unknown category '{cat}'")
        sub = str(row.get("subcategory", "")).strip()
        pay = str(row.get("payment_method", "")).strip() or "Cash"
        if kind == "expense" and pay not in PAYMENT_METHODS:
            problems.append(f"payment_method must be one of {', '.join(PAYMENT_METHODS)}")
        desc = str(row.get("description", "")).strip()
        vendor = str(row.get("vendor", "")).strip()
        status = "OK"
        if problems:
            status = "Error"
        else:
            key = (d.isoformat(), cat.lower(), round(amount, 2), desc.lower()) if kind == "income" else \
                  (d.isoformat(), cat.lower(), round(amount, 2), vendor.lower(), desc.lower())
            if key in dupes:
                status = "Duplicate - skipped"
            else:
                dupes.add(key)
                good.append({"date": d.isoformat(), "category": cat, "subcategory": sub, "amount": amount, "payment": pay,
                             "vendor": vendor, "description": desc, "receipt": str(row.get("receipt_ref", "")).strip()})
        report.append({"Row": i, "Status": status, "Problem": "; ".join(problems), "Date": row.get("date", ""), "Category": cat, "Amount": row.get("amount", "")})
    rep = pd.DataFrame(report)
    st.write(f"**{len(rep)} rows read:** {len(good)} ready to import, {int((rep['Status'] == 'Error').sum())} with errors, "
             f"{int(rep['Status'].str.startswith('Duplicate').sum())} duplicates.")
    show_table(rep)
    if good and st.button(f"✅ Import {len(good)} valid row(s)", type="primary", key=f"imp_btn_{kind}"):
        with tx() as conn:
            for r in good:
                if kind == "income":
                    cid = get_or_create_category(conn, "income_categories", r["category"])
                    conn.execute("INSERT INTO income(income_date, category_id, amount, description) VALUES (?,?,?,?)",
                                 (r["date"], cid, r["amount"], r["description"]))
                else:
                    cid = get_or_create_category(conn, "expense_categories", r["category"])
                    sid = get_or_create_subcategory(conn, cid, r["subcategory"]) if r["subcategory"] else None
                    conn.execute("INSERT INTO expenses(expense_date, category_id, subcategory_id, amount, payment_method, vendor, description, receipt_ref) "
                                 "VALUES (?,?,?,?,?,?,?,?)", (r["date"], cid, sid, r["amount"], r["payment"], r["vendor"], r["description"], r["receipt"]))
        flash("success", f"{len(good)} {kind} record(s) imported.")
        st.rerun()


def page_backup() -> None:
    st.title("Backup, Restore and Data")
    path = get_db_path()
    size_kb = path.stat().st_size / 1024 if path.exists() else 0
    if is_cloud():
        st.warning("**You are using the cloud version.** Files saved on Streamlit Community Cloud can disappear when the app restarts, "
                   "is redeployed or is moved to another server. Treat this copy as temporary: download a backup after every session in which you enter data. "
                   "Your laptop's database remains the master copy.", icon="☁️")
    else:
        st.info("This is the **local** version. Your database is saved permanently on this computer and is not reset when the app is closed or restarted.", icon="💾")
    last = get_setting("last_backup_download", "")
    st.caption(f"Database file: `{path}`  •  Size: {size_kb:,.0f} KB  •  Last backup downloaded from this app: "
               f"{datetime.fromisoformat(last):%d-%m-%Y %H:%M}" if last else f"Database file: `{path}`  •  Size: {size_kb:,.0f} KB  •  No backup downloaded yet")

    tab_bk, tab_rs, tab_csv = st.tabs(["⬇️ Download backup", "♻️ Restore", "📄 CSV import and export"])
    with tab_bk:
        st.subheader("Complete database backup")
        st.write("The backup file contains **everything**: income, expenses, budgets, grocery prices, bills, vehicles and settings. "
                 "Keep copies on a USB drive or in your own cloud storage. Use it to move to a new computer: install the app there and restore this file.")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        S(st.download_button, "⬇️ Download database backup (.db)", data=make_backup_bytes(), file_name=f"household_budget_backup_{stamp}.db",
          mime="application/octet-stream", type="primary", key="dl_db_backup", on_click=mark_backup_downloaded)
        st.write("")
        S(st.download_button, "⬇️ Download all data as CSV files (.zip)", data=export_all_csv_zip(), file_name=f"household_budget_csv_{stamp}.zip",
          mime="application/zip", key="dl_zip_backup", on_click=mark_backup_downloaded,
          help="Readable in Excel. Use the .db backup for restoring the whole application.")
        if not is_cloud():
            folder = backup_dir()
            files = sorted(folder.glob("*.db"), reverse=True) if folder.exists() else []
            st.subheader("Automatic daily copies on this computer")
            st.caption(f"Saved in `{folder}` (the last 15 days are kept). They are on the same computer, so they do not replace a backup stored elsewhere.")
            if files:
                show_table(pd.DataFrame({"File": [f.name for f in files[:15]],
                                         "Size (KB)": [round(f.stat().st_size / 1024) for f in files[:15]]}), num_cols=[])
    with tab_rs:
        st.subheader("Restore from a backup file")
        st.warning("Restoring **replaces all current data** with the contents of the backup file. A safety copy of the current data is saved first.")
        up = st.file_uploader("Choose a backup file (.db)", type=["db", "sqlite", "sqlite3"], key="restore_file")
        if up is not None:
            data = up.getvalue()
            ok, msg = validate_backup(data)
            (st.success if ok else st.error)(msg)
            if ok:
                confirm = st.checkbox("I understand that my current data will be replaced", key="restore_ok")
                if st.button("♻️ Restore this backup", type="primary", key="restore_btn"):
                    if not confirm:
                        st.error("Tick the confirmation box first.")
                    else:
                        try:
                            safety = restore_backup(data)
                            flash("success", f"Backup restored. A copy of the previous data was saved as {Path(safety).name} in the backups folder.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Restore failed; your data was not changed. {exc}")
    with tab_csv:
        st.subheader("Export a table")
        tables = {"Income": "SELECT i.income_date AS date, c.name AS category, i.amount, i.description FROM income i JOIN income_categories c ON c.id=i.category_id ORDER BY i.income_date",
                  "Expenses": "SELECT e.expense_date AS date, c.name AS category, COALESCE(s.name,'') AS subcategory, e.amount, e.payment_method, e.vendor, e.description, e.receipt_ref "
                              "FROM expenses e JOIN expense_categories c ON c.id=e.category_id LEFT JOIN subcategories s ON s.id=e.subcategory_id ORDER BY e.expense_date"}
        for name, sql in tables.items():
            df = query(sql)
            if not df.empty:
                df["date"] = [fmt_date(d) for d in df["date"]]
                S(st.download_button, f"⬇️ Download {name.lower()} (CSV)", data=df.to_csv(index=False).encode("utf-8-sig"),
                  file_name=f"{name.lower()}_{date.today():%Y%m%d}.csv", mime="text/csv", key=f"exp_{name}")
        st.caption("Grocery records are exported from the Groceries section (Import / Export tab).")
        st.subheader("Import income or expenses from CSV")
        st.caption("Columns: `date` (DD-MM-YYYY), `category`, `amount` and optionally `description`. Expenses also accept `subcategory`, "
                   "`payment_method`, `vendor`, `receipt_ref`. Rows are checked first; errors and duplicates are skipped.")
        kind = st.radio("Import into", ["income", "expense"], horizontal=True, key="imp_kind", format_func=str.capitalize)
        up = st.file_uploader("Choose a CSV file", type=["csv"], key=f"imp_file_{kind}")
        if up is not None:
            import_simple_csv(kind, up)


# ---- Settings ---------------------------------------------------------------------
def page_settings() -> None:
    st.title("Settings")
    tab_gen, tab_tax, tab_ai, tab_about = st.tabs(["General", "Tax rates", "AI model", "About and appearance"])
    with tab_gen:
        try:
            current = float(get_setting("opening_balance", "0") or 0)
        except ValueError:
            current = 0.0
        ob = st.number_input("Opening balance (Rs)", value=current, step=1000.0, format="%.2f", key="set_ob",
                             help="Money you had before the first transaction in this app. It is added to the 'Remaining balance' on the dashboard.")
        rd = st.number_input("Warn about bills due within (days)", min_value=1, max_value=60, value=int(get_setting("reminder_days", "7") or 7), key="set_rd")
        if st.button("💾 Save settings", type="primary", key="set_save"):
            set_setting("opening_balance", ob)
            set_setting("reminder_days", int(rd))
            flash("success", "Settings saved.")
            st.rerun()
        st.caption("Currency: Pakistani Rupees (Rs)  •  Number format: 1,234,567.00  •  Date format: DD-MM-YYYY")
    with tab_tax:
        st.write("Tax rates offered when you record grocery purchases. Nothing is hard-coded: add, change or switch off rates here.")
        taxes = query("SELECT id, name, rate, is_active FROM taxes ORDER BY rate, name")
        ed = taxes.rename(columns={"name": "Name", "rate": "Rate %", "is_active": "Active"}).copy()
        ed["Active"] = ed["Active"].astype(bool)
        edited = S(st.data_editor, ed, hide_index=True, disabled=["id"], key=f"tax_editor_{st.session_state.get('_ver', 0)}",
                   column_order=["Name", "Rate %", "Active"],
                   column_config={"Rate %": st.column_config.NumberColumn(min_value=0.0, max_value=100.0, step=0.5, format="%.2f")})
        if st.button("💾 Save tax rates", type="primary", key="tax_save"):
            names = [str(n).strip() for n in edited["Name"]]
            if any(not n for n in names) or len({n.lower() for n in names}) != len(names):
                st.error("Every tax rate needs a unique, non-empty name.")
            else:
                with tx() as conn:
                    for tid, n, r, a in zip(edited["id"], names, edited["Rate %"], edited["Active"]):
                        conn.execute("UPDATE taxes SET name=?, rate=?, is_active=? WHERE id=?", (n, float(r), int(bool(a)), int(tid)))
                flash("success", "Tax rates saved. Existing purchases keep the rate they were recorded with.")
                st.rerun()
        a, b, c = st.columns([2, 1, 1])
        new_name = a.text_input("New tax name (e.g. GST 5%)", key=k("tax_new_name"), max_chars=40)
        new_rate = b.number_input("Rate %", min_value=0.0, max_value=100.0, step=0.5, key=k("tax_new_rate"))
        c.write("")
        if c.button("Add tax rate", key=k("tax_new_btn")):
            err = valid_text(new_name, "Tax name", 40)
            if err:
                st.error(err)
            elif new_name.strip().lower() in [n.lower() for n in taxes["name"]]:
                st.error("A tax rate with this name already exists.")
            else:
                execute("INSERT INTO taxes(name, rate) VALUES (?,?)", (new_name.strip(), new_rate))
                done("tax", f"Tax rate '{new_name.strip()}' added.")
    with tab_ai:
        st.write("Model used for AI analysis. Groq changes its free models from time to time; if you see a 'model not found' message, "
                 "pick a current free model from the Groq console (console.groq.com) and enter its name here.")
        st.caption(f"Current model: **{groq_model()}**  •  API key found: **{'yes' if groq_api_key() else 'no'}**")
        model = st.text_input("Groq model name", value=get_setting("groq_model", "") or groq_model(), key="set_model", max_chars=80)
        m1, m2 = st.columns(2)
        if m1.button("💾 Save model", type="primary", key="set_model_save"):
            err = valid_text(model, "Model name", 80)
            if err or " " in model.strip():
                st.error(err or "A model name cannot contain spaces.")
            else:
                set_setting("groq_model", model.strip())
                flash("success", "Model saved.")
                st.rerun()
        if m2.button("Use default model", key="set_model_reset"):
            set_setting("groq_model", "")
            flash("success", f"Using the default model ({DEFAULT_GROQ_MODEL}) or the one in your secrets.")
            st.rerun()
    with tab_about:
        st.markdown(
            "**Light and dark mode:** click the **⋮** menu at the top right of the page → **Settings** → **Theme** and choose Light, Dark or "
            "*Use system setting*. The whole app, tables and charts follow your choice.\n\n"
            f"**Database location:** `{get_db_path()}`\n\n"
            "**Master copy:** keep your laptop's database as the master. The cloud version is a separate copy unless you restore a backup into it.")


# ============================================================================
# 6. MAIN
# ============================================================================
PAGES = {
    "🏠 Dashboard": "dashboard", "💵 Income": "income", "🎯 Budget": "budget", "🧾 Expenses": "expenses",
    "🛒 Groceries": "groceries", "🔔 Bills": "bills", "🚗 Vehicles": "vehicles", "📊 Reports": "reports",
    "🤖 AI Assistant": "ai", "💾 Backup and Data": "backup", "⚙️ Settings": "settings",
}


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    init_db()
    auto_local_backup()

    with st.sidebar:
        st.markdown(f"## 💰 {APP_TITLE}")
        page = st.radio("Go to", list(PAGES), label_visibility="collapsed", key="nav")
        st.divider()
        today = date.today()
        years = list(range(today.year - 10, today.year + 3))
        y = st.selectbox("Year", years, index=years.index(today.year), key="sel_year")
        m = st.selectbox("Month", range(1, 13), index=today.month - 1, format_func=lambda i: MONTH_NAMES[i - 1], key="sel_month")
        st.divider()
        st.caption("☁️ Cloud copy - download backups regularly" if is_cloud() else "💾 Saved permanently on this computer")

    show_flash()
    if is_cloud() and PAGES[page] != "backup":
        last = get_setting("last_backup_download", "")
        stale = not last or (datetime.now() - datetime.fromisoformat(last)).days >= 7
        if stale:
            st.warning("Cloud storage is not permanent. Please download a backup from *Backup and Data* soon.", icon="☁️")

    try:
        {"dashboard": lambda: page_dashboard(y, m), "income": lambda: page_income(y, m), "budget": lambda: page_budget(y, m),
         "expenses": lambda: page_expenses(y, m), "groceries": lambda: page_groceries(y, m), "bills": page_bills,
         "vehicles": lambda: page_vehicles(y, m), "reports": lambda: page_reports(y, m), "ai": lambda: page_ai(y, m),
         "backup": page_backup, "settings": page_settings}[PAGES[page]]()
    except sqlite3.Error as exc:
        st.error(f"A database error occurred and the last action was not saved: {exc}")
    except Exception as exc:  # keep the app usable and show a readable message
        st.error(f"Something went wrong: {exc}")
        with st.expander("Technical details"):
            st.exception(exc)


if __name__ == "__main__":
    main()
