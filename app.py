from flask import Flask, render_template, request, redirect, url_for, flash, session, abort, jsonify
import sqlite3
from datetime import datetime, timedelta
from functools import wraps
import os
import re
import secrets
from werkzeug.security import generate_password_hash, check_password_hash


# =========================================================
# APP CONFIGURATION
# =========================================================

app = Flask(__name__)

# SECURITY: Set SECRET_KEY as an environment variable in production
# (e.g. export SECRET_KEY="some-long-random-value").
# If it is not set, a random key is generated at startup instead of
# using a hardcoded value. Note that this means login sessions will
# be invalidated every time the app restarts unless SECRET_KEY is
# set explicitly.
app.secret_key = os.environ.get(
    "SECRET_KEY",
    secrets.token_hex(32)
)

BASE_DIR = os.path.dirname(
    os.path.abspath(__file__)
)

DATABASE = os.environ.get(
    "DATABASE_PATH",
    os.path.join(BASE_DIR, "database.db")
)


# =========================================================
# LOGIN CREDENTIALS
# =========================================================
# SECURITY: Change these via environment variables in production:
#   ADMIN_USERNAME=youruser
#   ADMIN_PASSWORD=your-strong-password
# If not set, defaults below are used (admin / admin123) — please
# change these before deploying anywhere outside your own machine.

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")

# This is only the STARTING/DEFAULT password hash (from the
# ADMIN_PASSWORD env var, or "admin123" if not set). Once the
# password is changed from within the app (Change Password page),
# the new hash is stored in the database and takes priority over
# this default — see get_current_password_hash() below.
DEFAULT_ADMIN_PASSWORD_HASH = generate_password_hash(
    os.environ.get("ADMIN_PASSWORD", "admin123")
)


def get_setting(conn, key, default=None):

    row = conn.execute(
        """
        SELECT value
        FROM settings
        WHERE key = ?
        """,
        (key,)
    ).fetchone()

    if row is None:
        return default

    return row["value"]


def set_setting(conn, key, value):

    conn.execute(
        """
        INSERT INTO settings (key, value)
        VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (key, value)
    )

    conn.commit()


def get_current_password_hash(conn):
    """Returns the admin password hash currently in effect —
    the one stored in the database if the password has ever been
    changed from within the app, otherwise the default from the
    ADMIN_PASSWORD environment variable."""

    return get_setting(
        conn,
        "admin_password_hash",
        default=DEFAULT_ADMIN_PASSWORD_HASH
    )


# =========================================================
# SHOP DETAILS (shown on printed bills)
# =========================================================
# SECURITY/CONFIG: change these via environment variables so the
# bill shows your real shop name/address/phone instead of the
# generic defaults:
#   SHOP_NAME=RTR Kirana Shop
#   SHOP_ADDRESS=Main Bazaar Road, Your City
#   SHOP_PHONE=9876543210
#   SHOP_GSTIN=xxxxxxxxxxxxxxx   (optional — leave unset if you
#                                 don't have a GSTIN, it will be
#                                 hidden from the bill automatically)

SHOP_NAME = os.environ.get("SHOP_NAME", "RTR Kirana Shop")
SHOP_ADDRESS = os.environ.get("SHOP_ADDRESS", "")
SHOP_PHONE = os.environ.get("SHOP_PHONE", "")
SHOP_GSTIN = os.environ.get("SHOP_GSTIN", "")


@app.context_processor
def inject_shop_details():
    return {
        "shop_name": SHOP_NAME,
        "shop_address": SHOP_ADDRESS,
        "shop_phone": SHOP_PHONE,
        "shop_gstin": SHOP_GSTIN
    }


# =========================================================
# AMOUNT IN WORDS (Indian numbering: lakh / crore)
# =========================================================

def number_to_words_inr(amount):

    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return ""

    rupees = int(amount)

    paise = round((amount - rupees) * 100)

    ones = [
        "", "One", "Two", "Three", "Four", "Five", "Six", "Seven",
        "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen",
        "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen",
        "Nineteen"
    ]

    tens = [
        "", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty",
        "Seventy", "Eighty", "Ninety"
    ]

    def two_digit(n):

        if n < 20:
            return ones[n]

        return (
            tens[n // 10]
            + (f" {ones[n % 10]}" if n % 10 else "")
        )

    def three_digit(n):

        if n >= 100:

            return (
                ones[n // 100]
                + " Hundred"
                + (f" {two_digit(n % 100)}" if n % 100 else "")
            )

        return two_digit(n)

    if rupees == 0:

        words = "Zero"

    else:

        parts = []

        crore = rupees // 10000000
        rupees %= 10000000

        lakh = rupees // 100000
        rupees %= 100000

        thousand = rupees // 1000
        rupees %= 1000

        hundred = rupees

        if crore:
            parts.append(f"{three_digit(crore)} Crore")

        if lakh:
            parts.append(f"{three_digit(lakh)} Lakh")

        if thousand:
            parts.append(f"{three_digit(thousand)} Thousand")

        if hundred:
            parts.append(three_digit(hundred))

        words = " ".join(parts)

    result = f"{words} Rupees"

    if paise:
        result += f" and {two_digit(paise)} Paise"

    return result + " Only"


app.jinja_env.filters["inr_words"] = number_to_words_inr


# =========================================================
# AUTHENTICATION HELPERS
# =========================================================

# Endpoints that do NOT require login.
PUBLIC_ENDPOINTS = {
    "login",
    "health",
    "static"
}


def login_required(view_func):
    """Decorator to protect a single route (kept for routes that
    need it explicitly). Most protection happens globally via the
    before_request hook below."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):

        if not session.get("logged_in"):

            flash("Please log in to continue.", "error")

            return redirect(url_for("login", next=request.path))

        return view_func(*args, **kwargs)

    return wrapped


@app.before_request
def require_login():
    """Globally block access to every route except the public ones
    unless the user is logged in."""

    if request.endpoint in PUBLIC_ENDPOINTS:
        return None

    if request.endpoint is None:
        # Unknown route (404) — let Flask handle it normally.
        return None

    if not session.get("logged_in"):

        flash("Please log in to continue.", "error")

        return redirect(url_for("login", next=request.path))

    return None


@app.before_request
def csrf_protect():
    """Validate the CSRF token on every state-changing (POST) request."""

    if request.method == "POST":

        token = session.get("csrf_token")

        form_token = request.form.get("csrf_token")

        if not token or not form_token or not secrets.compare_digest(token, form_token):

            abort(400, description="Invalid or missing CSRF token. Please refresh the page and try again.")


def get_csrf_token():
    """Generate (once per session) and return the CSRF token."""

    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)

    return session["csrf_token"]


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


# =========================================================
# LOGIN / LOGOUT
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if session.get("logged_in"):
        return redirect(url_for("home"))

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()

        current_hash = get_current_password_hash(conn)

        conn.close()

        if (
            username == ADMIN_USERNAME
            and check_password_hash(current_hash, password)
        ):

            session.clear()
            session["logged_in"] = True
            session["username"] = username

            flash("Logged in successfully.", "success")

            next_url = request.args.get("next") or url_for("home")

            return redirect(next_url)

        flash("Invalid username or password.", "error")

        return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():

    session.clear()

    flash("Logged out successfully.", "success")

    return redirect(url_for("login"))


@app.route("/change_password", methods=["GET", "POST"])
def change_password():

    if request.method == "POST":

        current_password = request.form.get("current_password", "")

        new_password = request.form.get("new_password", "")

        confirm_password = request.form.get("confirm_password", "")

        conn = get_db()

        current_hash = get_current_password_hash(conn)

        if not check_password_hash(current_hash, current_password):

            conn.close()

            flash(
                "Current password galat hai.",
                "error"
            )

            return redirect(url_for("change_password"))

        if len(new_password) < 4:

            conn.close()

            flash(
                "New password kam se kam 4 characters ka hona chahiye.",
                "error"
            )

            return redirect(url_for("change_password"))

        if new_password != confirm_password:

            conn.close()

            flash(
                "New password aur Confirm password match nahi kar rahe.",
                "error"
            )

            return redirect(url_for("change_password"))

        set_setting(
            conn,
            "admin_password_hash",
            generate_password_hash(new_password)
        )

        conn.close()

        flash(
            "Password successfully change ho gaya.",
            "success"
        )

        return redirect(url_for("home"))

    return render_template("change_password.html")


# =========================================================
# DATABASE CONNECTION
# =========================================================

def get_db():

    conn = sqlite3.connect(DATABASE)

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# =========================================================
# DATABASE COLUMN HELPER
# =========================================================

def add_column_if_missing(
    conn,
    table,
    column,
    definition
):

    columns = conn.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()

    column_names = [
        row["name"]
        for row in columns
    ]

    if column not in column_names:

        conn.execute(
            f"""
            ALTER TABLE {table}
            ADD COLUMN {column} {definition}
            """
        )


# =========================================================
# CREATE DATABASE
# =========================================================

def create_database():

    conn = get_db()

    # =====================================================
    # PRODUCTS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS products (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            name TEXT NOT NULL,

            category TEXT DEFAULT '',

            unit TEXT DEFAULT 'piece',

            purchase_price REAL DEFAULT 0,

            selling_price REAL DEFAULT 0,

            stock REAL DEFAULT 0,

            barcode TEXT DEFAULT '',

            created_at TEXT

        )
    """)

    add_column_if_missing(
        conn,
        "products",
        "category",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "products",
        "brand",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "products",
        "unit",
        "TEXT DEFAULT 'piece'"
    )

    add_column_if_missing(
        conn,
        "products",
        "purchase_price",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "products",
        "selling_price",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "products",
        "mrp",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "products",
        "stock",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "products",
        "barcode",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "products",
        "created_at",
        "TEXT"
    )


    # =====================================================
    # PURCHASES
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS purchases (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            product_id INTEGER,

            quantity REAL DEFAULT 0,

            purchase_price REAL DEFAULT 0,

            purchase_date TEXT

        )
    """)

    add_column_if_missing(
        conn,
        "purchases",
        "product_id",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "purchases",
        "quantity",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "purchases",
        "purchase_price",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "purchases",
        "purchase_date",
        "TEXT"
    )


    # =====================================================
    # CUSTOMERS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS customers (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            name TEXT NOT NULL,

            mobile TEXT UNIQUE,

            address TEXT DEFAULT '',

            created_at TEXT

        )
    """)

    add_column_if_missing(
        conn,
        "customers",
        "name",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "customers",
        "mobile",
        "TEXT"
    )

    add_column_if_missing(
        conn,
        "customers",
        "address",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "customers",
        "created_at",
        "TEXT"
    )


    # =====================================================
    # BILLS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS bills (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            bill_number TEXT UNIQUE,

            customer_id INTEGER,

            customer_name TEXT DEFAULT '',

            customer_mobile TEXT DEFAULT '',

            subtotal REAL DEFAULT 0,

            discount REAL DEFAULT 0,

            total REAL DEFAULT 0,

            payment_mode TEXT DEFAULT 'Cash',

            payment_method TEXT DEFAULT 'Cash',

            bill_date TEXT

        )
    """)

    add_column_if_missing(
        conn,
        "bills",
        "bill_number",
        "TEXT"
    )

    add_column_if_missing(
        conn,
        "bills",
        "customer_id",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "bills",
        "customer_name",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "bills",
        "customer_mobile",
        "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn,
        "bills",
        "subtotal",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bills",
        "discount",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bills",
        "total",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bills",
        "payment_mode",
        "TEXT DEFAULT 'Cash'"
    )

    add_column_if_missing(
        conn,
        "bills",
        "payment_method",
        "TEXT DEFAULT 'Cash'"
    )

    add_column_if_missing(
        conn,
        "bills",
        "bill_date",
        "TEXT"
    )

    add_column_if_missing(
        conn,
        "bills",
        "amount_received",
        "REAL"
    )

    add_column_if_missing(
        conn,
        "bills",
        "change_returned",
        "REAL"
    )


    # =====================================================
    # BILL ITEMS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS bill_items (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            bill_id INTEGER,

            product_id INTEGER,

            product_name TEXT,

            unit TEXT DEFAULT 'piece',

            price REAL DEFAULT 0,

            quantity REAL DEFAULT 0,

            amount REAL DEFAULT 0

        )
    """)

    add_column_if_missing(
        conn,
        "bill_items",
        "bill_id",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "product_id",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "product_name",
        "TEXT"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "unit",
        "TEXT DEFAULT 'piece'"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "price",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "quantity",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "amount",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "mrp",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "discount_percent",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "returned_quantity",
        "REAL DEFAULT 0"
    )


    # =====================================================
    # RETURNS (log of product returns against a bill)
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS returns (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            bill_id INTEGER,

            bill_item_id INTEGER,

            product_name TEXT,

            quantity REAL DEFAULT 0,

            amount REAL DEFAULT 0,

            return_date TEXT

        )
    """)


    # =====================================================
    # PAYMENTS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS payments (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            customer_id INTEGER,

            amount REAL DEFAULT 0,

            payment_date TEXT,

            payment_method TEXT DEFAULT 'Cash'

        )
    """)

    add_column_if_missing(
        conn,
        "payments",
        "customer_id",
        "INTEGER"
    )

    add_column_if_missing(
        conn,
        "payments",
        "amount",
        "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn,
        "payments",
        "payment_date",
        "TEXT"
    )

    add_column_if_missing(
        conn,
        "payments",
        "payment_method",
        "TEXT DEFAULT 'Cash'"
    )


    # =====================================================
    # SETTINGS (key-value store, e.g. changeable admin password)
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS settings (

            key TEXT PRIMARY KEY,

            value TEXT

        )
    """)


    # =====================================================
    # INDEXES
    # =====================================================

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_products_name
        ON products(name)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_products_barcode
        ON products(barcode)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_bills_date
        ON bills(bill_date)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_bills_customer
        ON bills(customer_id)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_bill_items_bill
        ON bill_items(bill_id)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS
        idx_payments_customer
        ON payments(customer_id)
    """)


    conn.commit()

    conn.close()


# =========================================================
# CUSTOMER HELPER
# =========================================================

def find_or_create_customer(
    conn,
    name,
    mobile="",
    address=""
):

    name = (name or "").strip()
    mobile = (mobile or "").strip()
    address = (address or "").strip()

    if not name:
        return None


    # Search by mobile

    if mobile:

        customer = conn.execute(
            """
            SELECT *
            FROM customers
            WHERE mobile = ?
            """,
            (mobile,)
        ).fetchone()

        if customer:

            conn.execute(
                """
                UPDATE customers
                SET
                    name = ?,
                    address = ?
                WHERE id = ?
                """,
                (
                    name,
                    address or customer["address"] or "",
                    customer["id"]
                )
            )

            return customer["id"]


    # Search by name + mobile

    customer = conn.execute(
        """
        SELECT *
        FROM customers
        WHERE LOWER(name) = LOWER(?)
        AND (
            mobile = ?
            OR (
                ? = ''
                AND (
                    mobile IS NULL
                    OR mobile = ''
                )
            )
        )
        LIMIT 1
        """,
        (
            name,
            mobile,
            mobile
        )
    ).fetchone()


    if customer:

        conn.execute(
            """
            UPDATE customers
            SET
                name = ?,
                mobile = ?,
                address = ?
            WHERE id = ?
            """,
            (
                name,
                mobile or customer["mobile"],
                address or customer["address"] or "",
                customer["id"]
            )
        )

        return customer["id"]


    # Create customer

    try:

        cursor = conn.execute(
            """
            INSERT INTO customers
            (
                name,
                mobile,
                address,
                created_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                name,
                mobile or None,
                address,
                datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            )
        )

        return cursor.lastrowid

    except sqlite3.IntegrityError:

        if mobile:

            customer = conn.execute(
                """
                SELECT id
                FROM customers
                WHERE mobile = ?
                """,
                (mobile,)
            ).fetchone()

            if customer:
                return customer["id"]

        return None


# =========================================================
# CUSTOMER BALANCE
# =========================================================

def get_customer_balance(
    conn,
    customer_id
):

    credit = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE customer_id = ?
        AND payment_method IN ('Credit', 'Udhaar')
        """,
        (customer_id,)
    ).fetchone()[0]


    payments = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        WHERE customer_id = ?
        """,
        (customer_id,)
    ).fetchone()[0]


    return (
        float(credit or 0)
        -
        float(payments or 0)
    )


# =========================================================
# HOME / DASHBOARD
# =========================================================

@app.route("/")
def home():

    conn = get_db()


    total_products = conn.execute(
        """
        SELECT COUNT(*)
        FROM products
        """
    ).fetchone()[0]


    total_stock = conn.execute(
        """
        SELECT COALESCE(SUM(stock), 0)
        FROM products
        """
    ).fetchone()[0]


    today = datetime.now().strftime(
        "%Y-%m-%d"
    )


    # IMPORTANT:
    # This query has exactly ONE ?
    # and exactly ONE value is supplied.

    today_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        """,
        (today + "%",)
    ).fetchone()[0]


    today_bills = conn.execute(
        """
        SELECT COUNT(*)
        FROM bills
        WHERE bill_date LIKE ?
        """,
        (today + "%",)
    ).fetchone()[0]


    week_ago = (
        datetime.now() - timedelta(days=7)
    ).strftime("%Y-%m-%d 00:00:00")

    week_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date >= ?
        """,
        (week_ago,)
    ).fetchone()[0]


    month_start = datetime.now().strftime("%Y-%m-01 00:00:00")

    month_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date >= ?
        """,
        (month_start,)
    ).fetchone()[0]


    thirty_days_ago = (
        datetime.now() - timedelta(days=30)
    ).strftime("%Y-%m-%d 00:00:00")

    best_sellers = conn.execute(
        """
        SELECT
            bi.product_name AS product_name,
            SUM(bi.quantity) AS total_qty,
            SUM(bi.amount) AS total_revenue
        FROM bill_items bi
        JOIN bills b ON b.id = bi.bill_id
        WHERE b.bill_date >= ?
        GROUP BY bi.product_name
        ORDER BY total_qty DESC
        LIMIT 5
        """,
        (thirty_days_ago,)
    ).fetchall()


    low_stock = conn.execute(
        """
        SELECT *
        FROM products
        WHERE stock <= 5
        ORDER BY stock ASC, name ASC
        """
    ).fetchall()


    products = conn.execute(
        """
        SELECT *
        FROM products
        ORDER BY id DESC
        """
    ).fetchall()


    total_credit = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE payment_method IN ('Credit', 'Udhaar')
        """
    ).fetchone()[0]


    total_customer_payments = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        """
    ).fetchone()[0]


    total_udhaar = (
        float(total_credit or 0)
        -
        float(total_customer_payments or 0)
    )


    if total_udhaar < 0:
        total_udhaar = 0


    conn.close()


    return render_template(
        "index.html",

        total_products=total_products,

        product_count=total_products,

        total_stock=total_stock,

        stock=total_stock,

        today_sales=today_sales,

        today_bills=today_bills,

        week_sales=week_sales,

        month_sales=month_sales,

        best_sellers=best_sellers,

        low_stock=low_stock,

        products=products,

        total_udhaar=total_udhaar
    )


# =========================================================
# ADD PRODUCT
# =========================================================

def _normalize_key(value):
    """Squash a category/brand value down to a comparison key:
    lowercase + remove ALL whitespace. This catches near-duplicates
    that differ only by spacing/case, e.g. "PAPAD,PASTA & VERMICHLLI"
    vs "PAPAD, PASTA & VERMICHLLI" vs "papad,pasta & vermichlli" —
    all treated as the same value."""

    return re.sub(
        r"\s+",
        "",
        (value or "").strip()
    ).lower()


def get_categories_and_brands(conn):
    """Distinct category/brand values already used on other products,
    so add/edit product forms can offer them as a dropdown. Values
    that only differ by case or by extra/odd whitespace are treated
    as the same value — only the first-seen spelling is kept."""

    def dedupe(raw_values):

        seen = {}

        for raw in raw_values:

            key = _normalize_key(raw)

            if not key:
                continue

            cleaned = re.sub(r"\s+", " ", raw.strip())

            if key not in seen:
                seen[key] = cleaned

        return sorted(
            seen.values(),
            key=lambda v: v.lower()
        )

    raw_categories = [
        row["category"]
        for row in conn.execute(
            """
            SELECT category
            FROM products
            WHERE category IS NOT NULL AND category != ''
            """
        ).fetchall()
    ]

    raw_brands = [
        row["brand"]
        for row in conn.execute(
            """
            SELECT brand
            FROM products
            WHERE brand IS NOT NULL AND brand != ''
            """
        ).fetchall()
    ]

    return dedupe(raw_categories), dedupe(raw_brands)


def normalize_category_or_brand(conn, column, value):
    """If a match for `value` (ignoring case AND extra/odd
    whitespace) already exists in the given column (category/brand),
    return that EXISTING value's exact spelling instead, so we never
    end up with near-duplicate values like "Grocery" / "grocery" or
    "PAPAD,PASTA & VERMICHLLI" / "PAPAD, PASTA  & VERMICHLLI ".
    If no match exists, return the whitespace-cleaned value as typed."""

    cleaned = re.sub(
        r"\s+",
        " ",
        (value or "").strip()
    )

    if not cleaned:
        return cleaned

    key = _normalize_key(cleaned)

    rows = conn.execute(
        f"""
        SELECT DISTINCT {column}
        FROM products
        WHERE {column} IS NOT NULL AND {column} != ''
        """
    ).fetchall()

    for row in rows:

        existing = row[column]

        if existing and _normalize_key(existing) == key:
            return existing

    return cleaned


@app.route(
    "/add-product",
    methods=["GET", "POST"]
)
def add_product_page():

    if request.method == "GET":

        conn = get_db()

        categories, brands = get_categories_and_brands(conn)

        conn.close()

        return render_template(
            "add_product.html",
            categories=categories,
            brands=brands
        )

    return save_product()


@app.route(
    "/add_product",
    methods=["POST"]
)
def add_product():

    return save_product()


def save_product():

    name = request.form.get(
        "name",
        ""
    ).strip()

    category = request.form.get(
        "category",
        ""
    ).strip()

    brand = request.form.get(
        "brand",
        ""
    ).strip()

    unit = request.form.get(
        "unit",
        "piece"
    ).strip()

    barcode = request.form.get(
        "barcode",
        ""
    ).strip()


    try:

        purchase_price = float(
            request.form.get(
                "purchase_price",
                0
            ) or 0
        )

        selling_price = float(
            request.form.get(
                "selling_price",
                0
            ) or 0
        )

        mrp = float(
            request.form.get(
                "mrp",
                0
            ) or 0
        )

        stock = float(
            request.form.get(
                "stock",
                0
            ) or 0
        )

    except ValueError:

        flash(
            "Invalid price or stock.",
            "error"
        )

        return redirect(
            url_for("add_product_page")
        )


    if not name:

        flash(
            "Product name is required.",
            "error"
        )

        return redirect(
            url_for("add_product_page")
        )


    if purchase_price < 0:

        flash(
            "Purchase price cannot be negative.",
            "error"
        )

        return redirect(
            url_for("add_product_page")
        )


    if selling_price < 0:

        flash(
            "Selling price cannot be negative.",
            "error"
        )

        return redirect(
            url_for("add_product_page")
        )


    if stock < 0:

        flash(
            "Stock cannot be negative.",
            "error"
        )

        return redirect(
            url_for("add_product_page")
        )


    conn = get_db()


    category = normalize_category_or_brand(
        conn, "category", category
    )

    brand = normalize_category_or_brand(
        conn, "brand", brand
    )


    if barcode:

        existing = conn.execute(
            """
            SELECT id
            FROM products
            WHERE barcode = ?
            """,
            (barcode,)
        ).fetchone()


        if existing:

            conn.close()

            flash(
                "This barcode already exists.",
                "error"
            )

            return redirect(
                url_for("add_product_page")
            )


    conn.execute(
        """
        INSERT INTO products
        (
            name,
            category,
            brand,
            unit,
            purchase_price,
            selling_price,
            mrp,
            stock,
            barcode,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            category,
            brand,
            unit or "piece",
            purchase_price,
            selling_price,
            mrp,
            stock,
            barcode,
            datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        )
    )


    conn.commit()

    conn.close()


    flash(
        "Product added successfully.",
        "success"
    )


    return redirect(
        url_for("products")
    )


# =========================================================
# PRODUCTS
# =========================================================

@app.route("/products")
def products():

    conn = get_db()

    products_list = conn.execute(
        """
        SELECT *
        FROM products
        ORDER BY name COLLATE NOCASE ASC
        """
    ).fetchall()

    conn.close()


    return render_template(
        "products.html",
        products=products_list
    )


# =========================================================
# EDIT PRODUCT
# =========================================================

@app.route(
    "/edit-product/<int:id>",
    methods=["GET", "POST"]
)
def edit_product(id):

    conn = get_db()


    product = conn.execute(
        """
        SELECT *
        FROM products
        WHERE id = ?
        """,
        (id,)
    ).fetchone()


    if product is None:

        conn.close()

        flash(
            "Product not found.",
            "error"
        )

        return redirect(
            url_for("products")
        )


    if request.method == "GET":

        categories, brands = get_categories_and_brands(conn)

        conn.close()

        return render_template(
            "edit_product.html",
            product=product,
            categories=categories,
            brands=brands
        )


    name = request.form.get(
        "name",
        ""
    ).strip()

    category = request.form.get(
        "category",
        ""
    ).strip()

    brand = request.form.get(
        "brand",
        ""
    ).strip()

    category = normalize_category_or_brand(
        conn, "category", category
    )

    brand = normalize_category_or_brand(
        conn, "brand", brand
    )

    unit = request.form.get(
        "unit",
        "piece"
    ).strip()

    barcode = request.form.get(
        "barcode",
        ""
    ).strip()


    try:

        stock = float(
            request.form.get(
                "stock",
                0
            ) or 0
        )

        purchase_price = float(
            request.form.get(
                "purchase_price",
                0
            ) or 0
        )

        selling_price = float(
            request.form.get(
                "selling_price",
                0
            ) or 0
        )

        mrp = float(
            request.form.get(
                "mrp",
                0
            ) or 0
        )

    except ValueError:

        conn.close()

        flash(
            "Invalid stock or price.",
            "error"
        )

        return redirect(
            url_for(
                "edit_product",
                id=id
            )
        )


    if not name:

        conn.close()

        flash(
            "Product name is required.",
            "error"
        )

        return redirect(
            url_for(
                "edit_product",
                id=id
            )
        )


    if stock < 0:

        conn.close()

        flash(
            "Stock cannot be negative.",
            "error"
        )

        return redirect(
            url_for(
                "edit_product",
                id=id
            )
        )


    if (
        purchase_price < 0
        or
        selling_price < 0
    ):

        conn.close()

        flash(
            "Price cannot be negative.",
            "error"
        )

        return redirect(
            url_for(
                "edit_product",
                id=id
            )
        )


    if barcode:

        existing = conn.execute(
            """
            SELECT id
            FROM products
            WHERE barcode = ?
            AND id != ?
            """,
            (
                barcode,
                id
            )
        ).fetchone()


        if existing:

            conn.close()

            flash(
                "This barcode is already used by another product.",
                "error"
            )

            return redirect(
                url_for(
                    "edit_product",
                    id=id
                )
            )


    conn.execute(
        """
        UPDATE products
        SET
            name = ?,
            category = ?,
            brand = ?,
            unit = ?,
            stock = ?,
            purchase_price = ?,
            selling_price = ?,
            mrp = ?,
            barcode = ?
        WHERE id = ?
        """,
        (
            name,
            category,
            brand,
            unit or "piece",
            stock,
            purchase_price,
            selling_price,
            mrp,
            barcode,
            id
        )
    )


    conn.commit()

    conn.close()


    flash(
        "Product updated successfully.",
        "success"
    )


    return redirect(
        url_for("products")
    )


# =========================================================
# DELETE PRODUCT
# =========================================================

@app.route(
    "/delete-product/<int:id>",
    methods=["POST"]
)
def delete_product_new(id):

    conn = get_db()


    product = conn.execute(
        """
        SELECT *
        FROM products
        WHERE id = ?
        """,
        (id,)
    ).fetchone()


    if product is None:

        conn.close()

        flash(
            "Product not found.",
            "error"
        )

        return redirect(
            url_for("products")
        )


    bill_item = conn.execute(
        """
        SELECT id
        FROM bill_items
        WHERE product_id = ?
        LIMIT 1
        """,
        (id,)
    ).fetchone()


    if bill_item:

        conn.close()

        flash(
            "This product cannot be deleted because it is already used in a bill. "
            "You can set its stock to 0 instead.",
            "error"
        )

        return redirect(
            url_for("products")
        )


    conn.execute(
        """
        DELETE FROM purchases
        WHERE product_id = ?
        """,
        (id,)
    )


    conn.execute(
        """
        DELETE FROM products
        WHERE id = ?
        """,
        (id,)
    )


    conn.commit()

    conn.close()


    flash(
        "Product deleted successfully.",
        "success"
    )


    return redirect(
        url_for("products")
    )


@app.route(
    "/delete_product/<int:id>",
    methods=["GET", "POST"]
)
def delete_product_old(id):

    return delete_product_new(id)


# =========================================================
# BILLING PAGE
# =========================================================

@app.route("/billing")
def billing():

    conn = get_db()


    products = conn.execute(
        """
        SELECT *
        FROM products
        WHERE stock > 0
        ORDER BY name COLLATE NOCASE ASC
        """
    ).fetchall()


    conn.close()


    return render_template(
        "billing.html",
        products=products
    )


# =========================================================
# LOOKUP CUSTOMER BY MOBILE (for billing auto-fill)
# =========================================================

@app.route("/api/customer_lookup")
def api_customer_lookup():

    mobile = request.args.get("mobile", "").strip()

    if not mobile:
        return jsonify({"found": False})

    conn = get_db()

    customer = conn.execute(
        """
        SELECT id, name, mobile, address
        FROM customers
        WHERE mobile = ?
        """,
        (mobile,)
    ).fetchone()

    conn.close()

    if customer is None:
        return jsonify({"found": False})

    return jsonify({
        "found": True,
        "name": customer["name"] or "",
        "address": customer["address"] or ""
    })


# =========================================================
# CREATE BILL
# =========================================================

@app.route(
    "/create_bill",
    methods=["POST"]
)
def create_bill():

    customer_name = request.form.get(
        "customer_name",
        ""
    ).strip()


    customer_mobile = request.form.get(
        "customer_mobile",
        ""
    ).strip()


    customer_address = request.form.get(
        "customer_address",
        ""
    ).strip()


    amount_received_raw = request.form.get(
        "amount_received",
        ""
    ).strip()

    try:
        amount_received = (
            float(amount_received_raw)
            if amount_received_raw
            else None
        )
    except ValueError:
        amount_received = None


    try:

        discount = float(
            request.form.get(
                "discount",
                0
            ) or 0
        )

    except ValueError:

        discount = 0


    payment_method = (
        request.form.get("payment_method")
        or
        request.form.get("payment_mode")
        or
        "Cash"
    ).strip()


    allowed_payment_methods = {
        "Cash",
        "UPI",
        "Credit",
        "Udhaar"
    }


    if payment_method not in allowed_payment_methods:

        payment_method = "Cash"


    if payment_method == "Udhaar":

        payment_method = "Credit"


    payment_mode = payment_method


    product_ids = request.form.getlist(
        "product_id"
    )

    quantities = request.form.getlist(
        "quantity"
    )

    rates = request.form.getlist(
        "rate"
    )

    item_discounts = request.form.getlist(
        "item_discount"
    )

    row_amounts = request.form.getlist(
        "row_amount"
    )

    units = request.form.getlist(
        "unit"
    )


    if not product_ids:

        flash(
            "No products selected.",
            "error"
        )

        return redirect(
            url_for("billing")
        )


    conn = get_db()


    try:

        # =================================================
        # BUILD CART (one entry per row — no merging, since
        # each row can now have its own Rate/Discount/Amount)
        # =================================================

        cart = []

        stock_needed = {}

        stock_available = {}

        stock_names = {}


        for index, product_id_text in enumerate(product_ids):

            quantity_text = (
                quantities[index]
                if index < len(quantities)
                else ""
            )

            rate_text = (
                rates[index]
                if index < len(rates)
                else ""
            )

            discount_text = (
                item_discounts[index]
                if index < len(item_discounts)
                else ""
            )

            amount_text = (
                row_amounts[index]
                if index < len(row_amounts)
                else ""
            )

            unit_text = (
                units[index]
                if index < len(units)
                else ""
            ).strip()

            try:

                product_id = int(
                    product_id_text
                )

                quantity = float(
                    quantity_text
                )

            except (
                ValueError,
                TypeError
            ):

                continue


            if quantity <= 0:
                continue


            product = conn.execute(
                """
                SELECT *
                FROM products
                WHERE id = ?
                """,
                (product_id,)
            ).fetchone()


            if product is None:
                continue


            default_price = float(
                product["selling_price"] or 0
            )

            try:
                rate = float(rate_text)
            except (ValueError, TypeError):
                rate = default_price

            if rate < 0:
                rate = default_price


            try:
                discount_percent = float(discount_text)
            except (ValueError, TypeError):
                discount_percent = 0

            if discount_percent < 0:
                discount_percent = 0

            if discount_percent > 100:
                discount_percent = 100


            computed_amount = round(
                rate * quantity * (1 - discount_percent / 100),
                2
            )

            try:
                amount = round(float(amount_text), 2)
            except (ValueError, TypeError):
                amount = computed_amount


            product_stock = float(
                product["stock"] or 0
            )

            stock_needed[product_id] = (
                stock_needed.get(product_id, 0) + quantity
            )

            stock_available[product_id] = product_stock

            stock_names[product_id] = product["name"]


            cart.append({
                "product_id": product["id"],
                "name": product["name"],
                "unit": unit_text or product["unit"] or "piece",
                "price": rate,
                "mrp": float(product["mrp"] or 0),
                "discount_percent": discount_percent,
                "quantity": quantity,
                "amount": amount
            })


        if not cart:

            raise ValueError(
                "Please select at least one product."
            )


        # =================================================
        # CHECK STOCK + TOTAL
        # =================================================

        for product_id, needed_qty in stock_needed.items():

            if needed_qty > stock_available[product_id]:

                raise ValueError(
                    f"Not enough stock for "
                    f"{stock_names[product_id]}. "
                    f"Available stock: "
                    f"{stock_available[product_id]:g}"
                )


        subtotal = sum(
            item["amount"] for item in cart
        )


        # =================================================
        # DISCOUNT
        # =================================================

        if discount < 0:

            discount = 0


        if discount > subtotal:

            discount = subtotal


        total = subtotal - discount


        # =================================================
        # CUSTOMER
        # =================================================

        customer_id = None


        if customer_name:

            customer_id = find_or_create_customer(
                conn,
                customer_name,
                customer_mobile,
                customer_address
            )


        # =================================================
        # BILL DATE
        # =================================================
        # NOTE: The bill_number used to be pre-computed as
        # "last bill id + 1" before inserting. Under concurrent
        # requests two bills could compute the same number before
        # either was inserted, causing a UNIQUE constraint failure.
        # To fix this without relying on NULL being allowed in the
        # bill_number column (older databases have it as NOT NULL),
        # we insert a temporary unique placeholder value, get the
        # guaranteed-unique autoincrement id from SQLite, then
        # immediately update bill_number to the real "INV-xxxxx"
        # value based on that id.

        bill_date = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        temp_bill_number = "TEMP-" + secrets.token_hex(8)

        change_returned = None

        if amount_received is not None and amount_received >= total:
            change_returned = round(amount_received - total, 2)


        # =================================================
        # SAVE BILL
        # =================================================

        cursor = conn.execute(
            """
            INSERT INTO bills
            (
                bill_number,
                customer_id,
                customer_name,
                customer_mobile,
                subtotal,
                discount,
                total,
                payment_mode,
                payment_method,
                bill_date,
                amount_received,
                change_returned
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                temp_bill_number,
                customer_id,
                customer_name,
                customer_mobile,
                subtotal,
                discount,
                total,
                payment_mode,
                payment_method,
                bill_date,
                amount_received,
                change_returned
            )
        )


        bill_id = cursor.lastrowid

        bill_number = f"INV-{bill_id:05d}"

        conn.execute(
            """
            UPDATE bills
            SET bill_number = ?
            WHERE id = ?
            """,
            (bill_number, bill_id)
        )


        # =================================================
        # BILL ITEMS + STOCK REDUCTION
        # =================================================

        for item in cart:

            conn.execute(
                """
                INSERT INTO bill_items
                (
                    bill_id,
                    product_id,
                    product_name,
                    unit,
                    price,
                    mrp,
                    discount_percent,
                    quantity,
                    amount
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bill_id,
                    item["product_id"],
                    item["name"],
                    item["unit"],
                    item["price"],
                    item["mrp"],
                    item["discount_percent"],
                    item["quantity"],
                    item["amount"]
                )
            )


            updated = conn.execute(
                """
                UPDATE products
                SET stock = stock - ?
                WHERE id = ?
                AND stock >= ?
                """,
                (
                    item["quantity"],
                    item["product_id"],
                    item["quantity"]
                )
            )


            if updated.rowcount != 1:

                raise ValueError(
                    f"Stock changed for "
                    f"{item['name']}. "
                    f"Please try again."
                )


        conn.commit()


        # =================================================
        # FETCH BILL
        # =================================================

        bill = conn.execute(
            """
            SELECT *
            FROM bills
            WHERE id = ?
            """,
            (bill_id,)
        ).fetchone()


        items = conn.execute(
            """
            SELECT *
            FROM bill_items
            WHERE bill_id = ?
            ORDER BY id
            """,
            (bill_id,)
        ).fetchall()


        conn.close()


        outstanding_balance = None

        if bill["customer_id"] and str(bill["payment_method"]).lower() in ("credit", "udhaar"):

            conn2 = get_db()

            outstanding_balance = get_customer_balance(
                conn2,
                bill["customer_id"]
            )

            conn2.close()


        return render_template(
            "bill.html",
            bill=bill,
            items=items,
            outstanding_balance=outstanding_balance
        )


    except Exception as e:

        conn.rollback()

        conn.close()


        flash(
            f"Bill create nahi hua: {str(e)}",
            "error"
        )


        return redirect(
            url_for("billing")
        )


# =========================================================
# BILL HISTORY
# =========================================================

@app.route("/bills")
def bills():

    conn = get_db()


    bills_list = conn.execute(
        """
        SELECT *
        FROM bills
        ORDER BY id DESC
        """
    ).fetchall()


    conn.close()


    return render_template(
        "bills.html",
        bills=bills_list
    )


# =========================================================
# SINGLE BILL
# =========================================================

@app.route(
    "/bill/<int:id>"
)
def view_bill(id):

    conn = get_db()


    bill = conn.execute(
        """
        SELECT *
        FROM bills
        WHERE id = ?
        """,
        (id,)
    ).fetchone()


    if bill is None:

        conn.close()

        flash(
            "Bill not found.",
            "error"
        )

        return redirect(
            url_for("bills")
        )


    items = conn.execute(
        """
        SELECT *
        FROM bill_items
        WHERE bill_id = ?
        ORDER BY id
        """,
        (id,)
    ).fetchall()


    conn.close()


    outstanding_balance = None

    if bill["customer_id"] and str(bill["payment_method"]).lower() in ("credit", "udhaar"):

        conn2 = get_db()

        outstanding_balance = get_customer_balance(
            conn2,
            bill["customer_id"]
        )

        conn2.close()


    return render_template(
        "bill.html",
        bill=bill,
        items=items,
        outstanding_balance=outstanding_balance
    )


# =========================================================
# DELETE BILL
# =========================================================

@app.route(
    "/bill/<int:id>/delete",
    methods=["POST"]
)
def delete_bill(id):

    conn = get_db()

    try:

        bill = conn.execute(
            """
            SELECT *
            FROM bills
            WHERE id = ?
            """,
            (id,)
        ).fetchone()

        if bill is None:

            conn.close()

            flash(
                "Bill not found.",
                "error"
            )

            return redirect(
                url_for("bills")
            )


        items = conn.execute(
            """
            SELECT *
            FROM bill_items
            WHERE bill_id = ?
            """,
            (id,)
        ).fetchall()


        # Restore stock for every item in this bill
        for item in items:

            if item["product_id"]:

                conn.execute(
                    """
                    UPDATE products
                    SET stock = stock + ?
                    WHERE id = ?
                    """,
                    (
                        item["quantity"],
                        item["product_id"]
                    )
                )


        conn.execute(
            """
            DELETE FROM bill_items
            WHERE bill_id = ?
            """,
            (id,)
        )

        conn.execute(
            """
            DELETE FROM bills
            WHERE id = ?
            """,
            (id,)
        )

        conn.commit()

        conn.close()

        flash(
            f"Bill {bill['bill_number']} deleted successfully. "
            f"Stock has been restored.",
            "success"
        )

        return redirect(
            url_for("bills")
        )

    except Exception as e:

        conn.rollback()

        conn.close()

        flash(
            f"Bill delete nahi hua: {str(e)}",
            "error"
        )

        return redirect(
            url_for("bills")
        )


# =========================================================
# RETURN PRODUCTS AGAINST A BILL
# =========================================================

@app.route(
    "/bill/<int:id>/return",
    methods=["GET", "POST"]
)
def return_bill(id):

    conn = get_db()

    bill = conn.execute(
        """
        SELECT *
        FROM bills
        WHERE id = ?
        """,
        (id,)
    ).fetchone()

    if bill is None:

        conn.close()

        flash(
            "Bill not found.",
            "error"
        )

        return redirect(
            url_for("bills")
        )


    if request.method == "GET":

        items = conn.execute(
            """
            SELECT *
            FROM bill_items
            WHERE bill_id = ?
            ORDER BY id
            """,
            (id,)
        ).fetchall()

        conn.close()

        return render_template(
            "return_bill.html",
            bill=bill,
            items=items
        )


    # =====================================================
    # POST — process the return
    # =====================================================

    try:

        item_ids = request.form.getlist("item_id")

        return_quantities = request.form.getlist("return_quantity")

        total_returned_amount = 0.0

        any_returned = False


        for index, item_id_text in enumerate(item_ids):

            qty_text = (
                return_quantities[index]
                if index < len(return_quantities)
                else ""
            )

            try:
                item_id = int(item_id_text)
                return_qty = float(qty_text) if qty_text else 0
            except (ValueError, TypeError):
                continue

            if return_qty <= 0:
                continue

            item = conn.execute(
                """
                SELECT *
                FROM bill_items
                WHERE id = ? AND bill_id = ?
                """,
                (item_id, id)
            ).fetchone()

            if item is None:
                continue

            already_returned = float(
                item["returned_quantity"] or 0
            )

            max_returnable = round(
                float(item["quantity"]) - already_returned,
                3
            )

            if return_qty > max_returnable:

                raise ValueError(
                    f"{item['product_name']}: sirf "
                    f"{max_returnable:g} hi return ho sakta hai "
                    f"(already {already_returned:g} return ho chuka hai)."
                )

            rate = float(item["price"] or 0)

            discount_percent = float(
                item["discount_percent"] or 0
            )

            return_amount = round(
                rate * return_qty * (1 - discount_percent / 100),
                2
            )

            total_returned_amount += return_amount

            any_returned = True


            # Restore stock
            if item["product_id"]:

                conn.execute(
                    """
                    UPDATE products
                    SET stock = stock + ?
                    WHERE id = ?
                    """,
                    (return_qty, item["product_id"])
                )


            # Track cumulative returned quantity on the line item
            conn.execute(
                """
                UPDATE bill_items
                SET returned_quantity = returned_quantity + ?
                WHERE id = ?
                """,
                (return_qty, item_id)
            )


            # Log this return
            conn.execute(
                """
                INSERT INTO returns
                (
                    bill_id,
                    bill_item_id,
                    product_name,
                    quantity,
                    amount,
                    return_date
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    id,
                    item_id,
                    item["product_name"],
                    return_qty,
                    return_amount,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                )
            )


        if not any_returned:

            conn.close()

            flash(
                "Koi return quantity nahi bhari gayi.",
                "error"
            )

            return redirect(
                url_for("return_bill", id=id)
            )


        # Recompute bill's subtotal/total after the return
        new_subtotal = round(
            float(bill["subtotal"] or 0) - total_returned_amount,
            2
        )

        if new_subtotal < 0:
            new_subtotal = 0

        new_total = round(
            new_subtotal - float(bill["discount"] or 0),
            2
        )

        if new_total < 0:
            new_total = 0

        conn.execute(
            """
            UPDATE bills
            SET subtotal = ?, total = ?
            WHERE id = ?
            """,
            (new_subtotal, new_total, id)
        )


        conn.commit()

        conn.close()

        flash(
            f"Return record ho gaya. ₹{total_returned_amount:.2f} "
            f"bill total se kam ho gaya hai.",
            "success"
        )

        return redirect(
            url_for("view_bill", id=id)
        )

    except ValueError as e:

        conn.rollback()

        conn.close()

        flash(str(e), "error")

        return redirect(
            url_for("return_bill", id=id)
        )

    except Exception as e:

        conn.rollback()

        conn.close()

        flash(
            f"Return process nahi hua: {str(e)}",
            "error"
        )

        return redirect(
            url_for("return_bill", id=id)
        )


# =========================================================
# EDIT BILL
# =========================================================

@app.route(
    "/bill/<int:id>/edit",
    methods=["GET", "POST"]
)
def edit_bill(id):

    conn = get_db()

    bill = conn.execute(
        """
        SELECT *
        FROM bills
        WHERE id = ?
        """,
        (id,)
    ).fetchone()

    if bill is None:

        conn.close()

        flash(
            "Bill not found.",
            "error"
        )

        return redirect(
            url_for("bills")
        )


    if request.method == "GET":

        items = conn.execute(
            """
            SELECT *
            FROM bill_items
            WHERE bill_id = ?
            ORDER BY id
            """,
            (id,)
        ).fetchall()

        products = conn.execute(
            """
            SELECT *
            FROM products
            ORDER BY name COLLATE NOCASE ASC
            """
        ).fetchall()

        conn.close()

        return render_template(
            "edit_bill.html",
            bill=bill,
            items=items,
            products=products
        )


    # =====================================================
    # POST — apply the edit
    # =====================================================

    try:

        customer_name = request.form.get(
            "customer_name", ""
        ).strip()

        customer_mobile = request.form.get(
            "customer_mobile", ""
        ).strip()

        customer_address = request.form.get(
            "customer_address", ""
        ).strip()

        discount = float(
            request.form.get("discount", 0) or 0
        )

        payment_mode = request.form.get(
            "payment_mode", "Cash"
        ).strip()

        if payment_mode not in ("Cash", "UPI", "Credit"):
            payment_mode = "Cash"

        payment_method = (
            "Credit"
            if payment_mode == "Credit"
            else payment_mode
        )

        amount_received_raw = request.form.get(
            "amount_received", ""
        ).strip()

        try:
            amount_received = (
                float(amount_received_raw)
                if amount_received_raw
                else None
            )
        except ValueError:
            amount_received = None


        product_ids = request.form.getlist("product_id")
        quantities = request.form.getlist("quantity")
        rates = request.form.getlist("rate")
        item_discounts = request.form.getlist("item_discount")
        row_amounts = request.form.getlist("row_amount")
        units = request.form.getlist("unit")


        # -------------------------------------------------
        # STEP 1: restore stock from the OLD version of
        # this bill before applying the new one
        # -------------------------------------------------

        old_items = conn.execute(
            """
            SELECT *
            FROM bill_items
            WHERE bill_id = ?
            """,
            (id,)
        ).fetchall()

        for old_item in old_items:

            if old_item["product_id"]:

                conn.execute(
                    """
                    UPDATE products
                    SET stock = stock + ?
                    WHERE id = ?
                    """,
                    (
                        old_item["quantity"],
                        old_item["product_id"]
                    )
                )

        conn.execute(
            """
            DELETE FROM bill_items
            WHERE bill_id = ?
            """,
            (id,)
        )


        # -------------------------------------------------
        # STEP 2: build the new cart (same logic as
        # create_bill — each row independent, own rate/
        # discount)
        # -------------------------------------------------

        cart = []

        stock_needed = {}

        stock_available = {}

        stock_names = {}


        for index, product_id_text in enumerate(product_ids):

            quantity_text = (
                quantities[index]
                if index < len(quantities)
                else ""
            )

            rate_text = (
                rates[index]
                if index < len(rates)
                else ""
            )

            discount_text = (
                item_discounts[index]
                if index < len(item_discounts)
                else ""
            )

            amount_text = (
                row_amounts[index]
                if index < len(row_amounts)
                else ""
            )

            unit_text = (
                units[index]
                if index < len(units)
                else ""
            ).strip()

            try:
                product_id = int(product_id_text)
                quantity = float(quantity_text)
            except (ValueError, TypeError):
                continue

            if quantity <= 0:
                continue

            product = conn.execute(
                """
                SELECT *
                FROM products
                WHERE id = ?
                """,
                (product_id,)
            ).fetchone()

            if product is None:
                continue

            default_price = float(product["selling_price"] or 0)

            try:
                rate = float(rate_text)
            except (ValueError, TypeError):
                rate = default_price

            if rate < 0:
                rate = default_price

            try:
                discount_percent = float(discount_text)
            except (ValueError, TypeError):
                discount_percent = 0

            if discount_percent < 0:
                discount_percent = 0
            if discount_percent > 100:
                discount_percent = 100

            computed_amount = round(
                rate * quantity * (1 - discount_percent / 100), 2
            )

            try:
                amount = round(float(amount_text), 2)
            except (ValueError, TypeError):
                amount = computed_amount

            product_stock = float(product["stock"] or 0)

            stock_needed[product_id] = (
                stock_needed.get(product_id, 0) + quantity
            )

            stock_available[product_id] = product_stock

            stock_names[product_id] = product["name"]

            cart.append({
                "product_id": product["id"],
                "name": product["name"],
                "unit": unit_text or product["unit"] or "piece",
                "price": rate,
                "mrp": float(product["mrp"] or 0),
                "discount_percent": discount_percent,
                "quantity": quantity,
                "amount": amount
            })

        if not cart:

            raise ValueError(
                "Please select at least one product."
            )

        for product_id, needed_qty in stock_needed.items():

            if needed_qty > stock_available[product_id]:

                raise ValueError(
                    f"Not enough stock for "
                    f"{stock_names[product_id]}. "
                    f"Available stock: "
                    f"{stock_available[product_id]:g}"
                )

        subtotal = sum(item["amount"] for item in cart)

        total = round(subtotal - discount, 2)

        if total < 0:
            total = 0


        # -------------------------------------------------
        # STEP 3: customer
        # -------------------------------------------------

        customer_id = None

        if customer_name:

            customer_id = find_or_create_customer(
                conn,
                customer_name,
                customer_mobile,
                customer_address
            )


        # -------------------------------------------------
        # STEP 4: update the bill row (keep bill_number
        # and bill_date unchanged)
        # -------------------------------------------------

        change_returned = None

        if amount_received is not None and amount_received >= total:
            change_returned = round(amount_received - total, 2)

        conn.execute(
            """
            UPDATE bills
            SET
                customer_id = ?,
                customer_name = ?,
                customer_mobile = ?,
                subtotal = ?,
                discount = ?,
                total = ?,
                payment_mode = ?,
                payment_method = ?,
                amount_received = ?,
                change_returned = ?
            WHERE id = ?
            """,
            (
                customer_id,
                customer_name,
                customer_mobile,
                subtotal,
                discount,
                total,
                payment_mode,
                payment_method,
                amount_received,
                change_returned,
                id
            )
        )


        # -------------------------------------------------
        # STEP 5: insert new items + deduct stock
        # -------------------------------------------------

        for item in cart:

            conn.execute(
                """
                INSERT INTO bill_items
                (
                    bill_id,
                    product_id,
                    product_name,
                    unit,
                    price,
                    mrp,
                    discount_percent,
                    quantity,
                    amount
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    id,
                    item["product_id"],
                    item["name"],
                    item["unit"],
                    item["price"],
                    item["mrp"],
                    item["discount_percent"],
                    item["quantity"],
                    item["amount"]
                )
            )

            result = conn.execute(
                """
                UPDATE products
                SET stock = stock - ?
                WHERE id = ? AND stock >= ?
                """,
                (
                    item["quantity"],
                    item["product_id"],
                    item["quantity"]
                )
            )

            if result.rowcount == 0:

                raise ValueError(
                    f"Not enough stock for {item['name']}."
                )


        conn.commit()

        conn.close()

        flash(
            f"Bill {bill['bill_number']} updated successfully.",
            "success"
        )

        return redirect(
            url_for("view_bill", id=id)
        )

    except ValueError as e:

        conn.rollback()

        conn.close()

        flash(
            str(e),
            "error"
        )

        return redirect(
            url_for("edit_bill", id=id)
        )

    except Exception as e:

        conn.rollback()

        conn.close()

        flash(
            f"Bill update nahi hua: {str(e)}",
            "error"
        )

        return redirect(
            url_for("edit_bill", id=id)
        )


# =========================================================
# STOCK MANAGEMENT
# =========================================================

@app.route("/stock")
def stock_page():
    """Show complete stock list and recent purchase/stock entries."""
    conn = get_db()

    try:
        products = conn.execute("""
            SELECT
                id,
                name,
                category,
                unit,
                COALESCE(purchase_price, 0) AS purchase_price,
                COALESCE(selling_price, 0) AS selling_price,
                COALESCE(stock, 0) AS stock,
                barcode,
                created_at
            FROM products
            ORDER BY name COLLATE NOCASE ASC
        """).fetchall()

        # Recent stock purchase history is passed to stock.html.
        # This is safe even if the template does not use it.
        purchases = conn.execute("""
            SELECT
                pu.id,
                pu.product_id,
                pu.quantity,
                COALESCE(pu.purchase_price, 0) AS purchase_price,
                pu.purchase_date,
                p.name AS product_name,
                COALESCE(p.unit, 'piece') AS unit
            FROM purchases pu
            LEFT JOIN products p ON p.id = pu.product_id
            ORDER BY pu.id DESC
            LIMIT 100
        """).fetchall()

        low_stock = conn.execute("""
            SELECT *
            FROM products
            WHERE COALESCE(stock, 0) <= 5
            ORDER BY COALESCE(stock, 0) ASC, name COLLATE NOCASE ASC
        """).fetchall()

        total_stock = conn.execute("""
            SELECT COALESCE(SUM(stock), 0)
            FROM products
        """).fetchone()[0]

        total_stock_value = conn.execute("""
            SELECT COALESCE(SUM(COALESCE(stock, 0) * COALESCE(purchase_price, 0)), 0)
            FROM products
        """).fetchone()[0]

        total_selling_value = conn.execute("""
            SELECT COALESCE(SUM(COALESCE(stock, 0) * COALESCE(selling_price, 0)), 0)
            FROM products
        """).fetchone()[0]

        return render_template(
            "stock.html",
            products=products,
            purchases=purchases,
            low_stock=low_stock,
            total_stock=float(total_stock or 0),
            total_stock_value=float(total_stock_value or 0),
            total_selling_value=float(total_selling_value or 0)
        )

    except Exception as e:
        app.logger.exception("Stock page error")
        flash(f"Stock page load नहीं हुआ: {e}", "error")
        return redirect(url_for("home"))

    finally:
        conn.close()


@app.route("/stock-old")
def stock():
    return stock_page()


# =========================================================
# ADD STOCK
# =========================================================

@app.route("/add_stock", methods=["POST"])
def add_stock():
    """Add stock and create a purchase history record atomically."""

    product_id_text = request.form.get("product_id", "").strip()
    quantity_text = request.form.get("quantity", "").strip()
    purchase_price_text = request.form.get("purchase_price", "").strip()

    try:
        product_id = int(product_id_text)
    except (ValueError, TypeError):
        flash("Please select a valid product.", "error")
        return redirect(url_for("stock_page"))

    try:
        quantity = float(quantity_text or 0)
    except (ValueError, TypeError):
        flash("Please enter a valid quantity.", "error")
        return redirect(url_for("stock_page"))

    # If purchase price is left empty, keep the product's existing
    # purchase price instead of accidentally changing it to ₹0.
    if purchase_price_text == "":
        purchase_price = None
    else:
        try:
            purchase_price = float(purchase_price_text)
        except (ValueError, TypeError):
            flash("Please enter a valid purchase price.", "error")
            return redirect(url_for("stock_page"))

    if quantity <= 0:
        flash("Quantity must be greater than 0.", "error")
        return redirect(url_for("stock_page"))

    if purchase_price is not None and purchase_price < 0:
        flash("Purchase price cannot be negative.", "error")
        return redirect(url_for("stock_page"))

    conn = get_db()

    try:
        product = conn.execute("""
            SELECT
                id,
                name,
                unit,
                COALESCE(stock, 0) AS stock,
                COALESCE(purchase_price, 0) AS purchase_price
            FROM products
            WHERE id = ?
        """, (product_id,)).fetchone()

        if product is None:
            flash("Product not found.", "error")
            return redirect(url_for("stock_page"))

        old_stock = float(product["stock"] or 0)
        new_stock = old_stock + quantity

        final_purchase_price = (
            purchase_price
            if purchase_price is not None
            else float(product["purchase_price"] or 0)
        )

        # Update product stock.
        updated = conn.execute("""
            UPDATE products
            SET
                stock = ?,
                purchase_price = ?
            WHERE id = ?
        """, (
            new_stock,
            final_purchase_price,
            product_id
        ))

        if updated.rowcount != 1:
            raise ValueError("Product stock could not be updated.")

        # Save purchase/stock history.
        conn.execute("""
            INSERT INTO purchases
            (
                product_id,
                quantity,
                purchase_price,
                purchase_date
            )
            VALUES (?, ?, ?, ?)
        """, (
            product_id,
            quantity,
            final_purchase_price,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

        conn.commit()

        flash(
            f"{quantity:g} {product['unit'] or 'piece'} stock added successfully. "
            f"New stock: {new_stock:g}",
            "success"
        )

        return redirect(url_for("stock_page"))

    except Exception as e:
        conn.rollback()
        app.logger.exception("Add stock error")
        flash(f"Stock update नहीं हुआ: {e}", "error")
        return redirect(url_for("stock_page"))

    finally:
        conn.close()


# Optional compatibility route for forms using /add-stock.
@app.route("/add-stock", methods=["POST"])
def add_stock_compatibility():
    return add_stock()


# =========================================================
# STOCK ADJUSTMENT
# =========================================================

@app.route("/update_stock/<int:product_id>", methods=["POST"])
def update_stock(product_id):
    """Set a product's stock to an exact value when stock correction is needed."""

    try:
        new_stock = float(request.form.get("stock", "0") or 0)
    except (ValueError, TypeError):
        flash("Please enter a valid stock quantity.", "error")
        return redirect(url_for("stock_page"))

    if new_stock < 0:
        flash("Stock cannot be negative.", "error")
        return redirect(url_for("stock_page"))

    conn = get_db()

    try:
        product = conn.execute("""
            SELECT id, name, stock
            FROM products
            WHERE id = ?
        """, (product_id,)).fetchone()

        if product is None:
            flash("Product not found.", "error")
            return redirect(url_for("stock_page"))

        conn.execute("""
            UPDATE products
            SET stock = ?
            WHERE id = ?
        """, (new_stock, product_id))

        conn.commit()

        flash(
            f"{product['name']} stock updated to {new_stock:g}.",
            "success"
        )
        return redirect(url_for("stock_page"))

    except Exception as e:
        conn.rollback()
        app.logger.exception("Stock adjustment error")
        flash(f"Stock update नहीं हुआ: {e}", "error")
        return redirect(url_for("stock_page"))

    finally:
        conn.close()


# =========================================================
# CUSTOMERS
# =========================================================

@app.route("/customers")
def customers():

    conn = get_db()

    sort_by = request.args.get("sort", "name")


    order_clause = "c.name COLLATE NOCASE ASC"

    if sort_by == "balance":
        order_clause = "balance DESC, c.name COLLATE NOCASE ASC"


    customers_list = conn.execute(
        f"""
        SELECT

            c.id,

            c.name,

            c.mobile,

            c.address,

            COALESCE(
                (
                    SELECT SUM(b.total)
                    FROM bills b
                    WHERE b.customer_id = c.id
                    AND b.payment_method
                        IN ('Credit', 'Udhaar')
                ),
                0
            )
            -
            COALESCE(
                (
                    SELECT SUM(p.amount)
                    FROM payments p
                    WHERE p.customer_id = c.id
                ),
                0
            ) AS balance

        FROM customers c

        ORDER BY {order_clause}
        """
    ).fetchall()


    conn.close()


    return render_template(
        "customers.html",
        customers=customers_list,
        sort_by=sort_by
    )


# =========================================================
# CUSTOMER DETAIL
# =========================================================

@app.route(
    "/customer/<int:customer_id>"
)
def customer_detail(customer_id):

    conn = get_db()


    customer = conn.execute(
        """
        SELECT *
        FROM customers
        WHERE id = ?
        """,
        (customer_id,)
    ).fetchone()


    if customer is None:

        conn.close()

        flash(
            "Customer not found.",
            "error"
        )

        return redirect(
            url_for("customers")
        )


    credit_bills = conn.execute(
        """
        SELECT *
        FROM bills
        WHERE customer_id = ?
        AND payment_method
            IN ('Credit', 'Udhaar')
        ORDER BY id DESC
        """,
        (customer_id,)
    ).fetchall()


    payments = conn.execute(
        """
        SELECT *
        FROM payments
        WHERE customer_id = ?
        ORDER BY id DESC
        """,
        (customer_id,)
    ).fetchall()


    total_credit = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE customer_id = ?
        AND payment_method
            IN ('Credit', 'Udhaar')
        """,
        (customer_id,)
    ).fetchone()[0]


    total_payment = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        WHERE customer_id = ?
        """,
        (customer_id,)
    ).fetchone()[0]


    balance = (
        float(total_credit or 0)
        -
        float(total_payment or 0)
    )


    conn.close()


    return render_template(
        "customer_detail.html",

        customer=customer,

        credit_bills=credit_bills,

        payments=payments,

        total_credit=total_credit,

        total_payment=total_payment,

        balance=balance
    )


# =========================================================
# EDIT CUSTOMER
# =========================================================

@app.route(
    "/customer/<int:customer_id>/edit",
    methods=["GET", "POST"]
)
def edit_customer(customer_id):

    conn = get_db()

    customer = conn.execute(
        """
        SELECT *
        FROM customers
        WHERE id = ?
        """,
        (customer_id,)
    ).fetchone()

    if customer is None:

        conn.close()

        flash(
            "Customer not found.",
            "error"
        )

        return redirect(
            url_for("customers")
        )

    if request.method == "POST":

        name = request.form.get(
            "name", ""
        ).strip()

        mobile = request.form.get(
            "mobile", ""
        ).strip()

        address = request.form.get(
            "address", ""
        ).strip()

        if not name:

            conn.close()

            flash(
                "Customer name is required.",
                "error"
            )

            return redirect(
                url_for(
                    "edit_customer",
                    customer_id=customer_id
                )
            )

        try:

            conn.execute(
                """
                UPDATE customers
                SET
                    name = ?,
                    mobile = ?,
                    address = ?
                WHERE id = ?
                """,
                (
                    name,
                    mobile or None,
                    address,
                    customer_id
                )
            )

            conn.commit()

            conn.close()

            flash(
                "Customer updated successfully.",
                "success"
            )

            return redirect(
                url_for(
                    "customer_detail",
                    customer_id=customer_id
                )
            )

        except sqlite3.IntegrityError:

            conn.close()

            flash(
                "Ye mobile number pehle se doosre customer ke saath registered hai.",
                "error"
            )

            return redirect(
                url_for(
                    "edit_customer",
                    customer_id=customer_id
                )
            )

    conn.close()

    return render_template(
        "edit_customer.html",
        customer=customer
    )


# =========================================================
# DELETE CUSTOMER
# =========================================================

@app.route(
    "/customer/<int:customer_id>/delete",
    methods=["POST"]
)
def delete_customer(customer_id):

    conn = get_db()

    customer = conn.execute(
        """
        SELECT *
        FROM customers
        WHERE id = ?
        """,
        (customer_id,)
    ).fetchone()

    if customer is None:

        conn.close()

        flash(
            "Customer not found.",
            "error"
        )

        return redirect(
            url_for("customers")
        )

    bill_count = conn.execute(
        """
        SELECT COUNT(*) AS c
        FROM bills
        WHERE customer_id = ?
        """,
        (customer_id,)
    ).fetchone()["c"]

    if bill_count > 0:

        conn.close()

        flash(
            "Ye customer delete nahi ho sakta kyunki iske naam pe bills "
            "bane hue hain. Sirf naam/mobile/address edit kar sakte ho.",
            "error"
        )

        return redirect(
            url_for(
                "customer_detail",
                customer_id=customer_id
            )
        )

    payment_count = conn.execute(
        """
        SELECT COUNT(*) AS c
        FROM payments
        WHERE customer_id = ?
        """,
        (customer_id,)
    ).fetchone()["c"]

    if payment_count > 0:

        conn.close()

        flash(
            "Ye customer delete nahi ho sakta kyunki iske payment records "
            "maujood hain.",
            "error"
        )

        return redirect(
            url_for(
                "customer_detail",
                customer_id=customer_id
            )
        )

    conn.execute(
        """
        DELETE FROM customers
        WHERE id = ?
        """,
        (customer_id,)
    )

    conn.commit()

    conn.close()

    flash(
        "Customer deleted successfully.",
        "success"
    )

    return redirect(
        url_for("customers")
    )


# =========================================================
# ADD CUSTOMER
# =========================================================

@app.route(
    "/add_customer",
    methods=["POST"]
)
def add_customer():

    name = request.form.get(
        "name",
        ""
    ).strip()

    mobile = request.form.get(
        "mobile",
        ""
    ).strip()

    address = request.form.get(
        "address",
        ""
    ).strip()


    if not name:

        flash(
            "Customer name is required.",
            "error"
        )

        return redirect(
            url_for("customers")
        )


    conn = get_db()


    if mobile:

        existing = conn.execute(
            """
            SELECT id
            FROM customers
            WHERE mobile = ?
            """,
            (mobile,)
        ).fetchone()


        if existing:

            conn.close()

            flash(
                "Customer with this mobile number already exists.",
                "error"
            )

            return redirect(
                url_for("customers")
            )


    try:

        conn.execute(
            """
            INSERT INTO customers
            (
                name,
                mobile,
                address,
                created_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                name,
                mobile or None,
                address,
                datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            )
        )


        conn.commit()

        conn.close()


    except sqlite3.IntegrityError:

        conn.close()

        flash(
            "Customer could not be added. "
            "Mobile number may already exist.",
            "error"
        )

        return redirect(
            url_for("customers")
        )


    flash(
        "Customer added successfully.",
        "success"
    )


    return redirect(
        url_for("customers")
    )


# =========================================================
# CUSTOMER PAYMENT
# =========================================================

@app.route(
    "/payment/<int:customer_id>",
    methods=["POST"]
)
def payment(customer_id):

    try:

        amount = float(
            request.form.get(
                "amount",
                0
            ) or 0
        )

    except ValueError:

        flash(
            "Invalid payment amount.",
            "error"
        )

        return redirect(
            url_for(
                "customer_detail",
                customer_id=customer_id
            )
        )


    if amount <= 0:

        flash(
            "Payment amount must be greater than 0.",
            "error"
        )

        return redirect(
            url_for(
                "customer_detail",
                customer_id=customer_id
            )
        )


    conn = get_db()


    customer = conn.execute(
        """
        SELECT *
        FROM customers
        WHERE id = ?
        """,
        (customer_id,)
    ).fetchone()


    if customer is None:

        conn.close()

        flash(
            "Customer not found.",
            "error"
        )

        return redirect(
            url_for("customers")
        )


    balance = get_customer_balance(
        conn,
        customer_id
    )


    if amount > balance:

        conn.close()

        flash(
            f"Payment ₹{amount:.2f} is greater than "
            f"current udhaar ₹{balance:.2f}.",
            "error"
        )

        return redirect(
            url_for(
                "customer_detail",
                customer_id=customer_id
            )
        )


    payment_method = request.form.get(
        "payment_method",
        "Cash"
    ).strip()


    if payment_method not in [
        "Cash",
        "UPI"
    ]:

        payment_method = "Cash"


    conn.execute(
        """
        INSERT INTO payments
        (
            customer_id,
            amount,
            payment_date,
            payment_method
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            customer_id,
            amount,
            datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            payment_method
        )
    )


    conn.commit()

    conn.close()


    flash(
        "Customer payment recorded successfully.",
        "success"
    )


    return redirect(
        url_for(
            "customer_detail",
            customer_id=customer_id
        )
    )


# =========================================================
# SALES REPORT
# =========================================================

@app.route("/sales-report")
def sales_report():

    conn = get_db()


    today = datetime.now().strftime(
        "%Y-%m-%d"
    )


    selected_date = request.args.get(
        "date",
        today
    )


    try:

        datetime.strptime(
            selected_date,
            "%Y-%m-%d"
        )

    except ValueError:

        selected_date = today


    date_pattern = selected_date + "%"


    total_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        """,
        (date_pattern,)
    ).fetchone()[0]


    total_bills = conn.execute(
        """
        SELECT COUNT(*)
        FROM bills
        WHERE bill_date LIKE ?
        """,
        (date_pattern,)
    ).fetchone()[0]


    cash_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        AND payment_method = 'Cash'
        """,
        (date_pattern,)
    ).fetchone()[0]


    upi_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        AND payment_method = 'UPI'
        """,
        (date_pattern,)
    ).fetchone()[0]


    credit_sales = conn.execute(
        """
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        AND payment_method
            IN ('Credit', 'Udhaar')
        """,
        (date_pattern,)
    ).fetchone()[0]


    bills_list = conn.execute(
        """
        SELECT *
        FROM bills
        WHERE bill_date LIKE ?
        ORDER BY id DESC
        """,
        (date_pattern,)
    ).fetchall()


    conn.close()


    return render_template(
        "sales_report.html",

        selected_date=selected_date,

        total_sales=total_sales,

        total_bills=total_bills,

        cash_sales=cash_sales,

        upi_sales=upi_sales,

        credit_sales=credit_sales,

        bills=bills_list
    )


# =========================================================
# HEALTH CHECK
# =========================================================

@app.route("/health")
def health():

    return "OK", 200


# =========================================================
# DATABASE INITIALIZATION
# =========================================================

create_database()


# =========================================================
# RUN APP
# =========================================================

if __name__ == "__main__":

    # SECURITY: debug mode is OFF by default. Only enable it for
    # local development by setting FLASK_DEBUG=1 — never in
    # production, since Flask's debugger allows remote code
    # execution if it's ever exposed to the internet.
    app.run(
        host="0.0.0.0",
        port=int(
            os.environ.get(
                "PORT",
                5000
            )
        ),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1"
    )