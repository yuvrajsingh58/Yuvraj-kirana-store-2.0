from flask import Flask, render_template, request, redirect, url_for
import sqlite3
from datetime import datetime

app = Flask(__name__)

DATABASE = "database.db"


# =========================================================
# DATABASE
# =========================================================

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def add_column_if_missing(conn, table, column, definition):

    columns = conn.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()

    column_names = [row["name"] for row in columns]

    if column not in column_names:
        conn.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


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
            barcode TEXT DEFAULT ''
        )
    """)

    add_column_if_missing(
        conn, "products", "category", "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn, "products", "unit", "TEXT DEFAULT 'piece'"
    )

    add_column_if_missing(
        conn, "products", "purchase_price", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "products", "selling_price", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "products", "stock", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "products", "barcode", "TEXT DEFAULT ''"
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
        conn, "purchases", "product_id", "INTEGER"
    )

    add_column_if_missing(
        conn, "purchases", "quantity", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "purchases", "purchase_price", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "purchases", "purchase_date", "TEXT"
    )

    # =====================================================
    # BILLS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bill_number TEXT UNIQUE,
            customer_name TEXT DEFAULT '',
            customer_mobile TEXT DEFAULT '',
            subtotal REAL DEFAULT 0,
            discount REAL DEFAULT 0,
            total REAL DEFAULT 0,
            payment_mode TEXT DEFAULT 'Cash',
            payment_method TEXT NOT NULL DEFAULT 'Cash',
            bill_date TEXT
        )
    """)

    add_column_if_missing(
        conn, "bills", "bill_number", "TEXT"
    )

    add_column_if_missing(
        conn, "bills", "customer_name", "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn, "bills", "customer_mobile", "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn, "bills", "subtotal", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "bills", "discount", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "bills", "total", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "bills", "payment_mode", "TEXT DEFAULT 'Cash'"
    )

    add_column_if_missing(
        conn,
        "bills",
        "payment_method",
        "TEXT NOT NULL DEFAULT 'Cash'"
    )

    add_column_if_missing(
        conn, "bills", "bill_date", "TEXT"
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
            unit TEXT NOT NULL DEFAULT 'piece',
            price REAL DEFAULT 0,
            quantity REAL DEFAULT 0,
            amount REAL DEFAULT 0
        )
    """)

    add_column_if_missing(
        conn, "bill_items", "bill_id", "INTEGER"
    )

    add_column_if_missing(
        conn, "bill_items", "product_id", "INTEGER"
    )

    add_column_if_missing(
        conn, "bill_items", "product_name", "TEXT"
    )

    add_column_if_missing(
        conn,
        "bill_items",
        "unit",
        "TEXT NOT NULL DEFAULT 'piece'"
    )

    add_column_if_missing(
        conn, "bill_items", "price", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "bill_items", "quantity", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "bill_items", "amount", "REAL DEFAULT 0"
    )

    # =====================================================
    # CUSTOMERS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            mobile TEXT UNIQUE,
            address TEXT DEFAULT ''
        )
    """)

    add_column_if_missing(
        conn, "customers", "name", "TEXT DEFAULT ''"
    )

    add_column_if_missing(
        conn, "customers", "mobile", "TEXT"
    )

    add_column_if_missing(
        conn, "customers", "address", "TEXT DEFAULT ''"
    )

    # =====================================================
    # PAYMENTS
    # =====================================================

    conn.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER,
            amount REAL DEFAULT 0,
            payment_date TEXT
        )
    """)

    add_column_if_missing(
        conn, "payments", "customer_id", "INTEGER"
    )

    add_column_if_missing(
        conn, "payments", "amount", "REAL DEFAULT 0"
    )

    add_column_if_missing(
        conn, "payments", "payment_date", "TEXT"
    )

    conn.commit()
    conn.close()


# =========================================================
# DASHBOARD
# =========================================================

@app.route("/")
def home():

    conn = get_db()

    total_products = conn.execute("""
        SELECT COUNT(*)
        FROM products
    """).fetchone()[0]

    total_stock = conn.execute("""
        SELECT COALESCE(SUM(stock), 0)
        FROM products
    """).fetchone()[0]

    today = datetime.now().strftime("%Y-%m-%d")

    today_sales = conn.execute("""
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
    """, (
        today + "%",
    )).fetchone()[0]

    today_bills = conn.execute("""
        SELECT COUNT(*)
        FROM bills
        WHERE bill_date LIKE ?
    """, (
        today + "%",
    )).fetchone()[0]

    low_stock = conn.execute("""
        SELECT *
        FROM products
        WHERE stock <= 5
        ORDER BY stock ASC
    """).fetchall()

    products = conn.execute("""
        SELECT *
        FROM products
        ORDER BY id DESC
    """).fetchall()

    # Total Udhaar
    total_credit = conn.execute("""
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE payment_method IN ('Credit', 'Udhaar')
    """).fetchone()[0]

    total_customer_payments = conn.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
    """).fetchone()[0]

    total_udhaar = total_credit - total_customer_payments

    conn.close()

    return render_template(
        "index.html",
        total_products=total_products,
        product_count=total_products,
        total_stock=total_stock,
        stock=total_stock,
        today_sales=today_sales,
        today_bills=today_bills,
        low_stock=low_stock,
        products=products,
        total_udhaar=total_udhaar
    )


# =========================================================
# ADD PRODUCT
# =========================================================

@app.route("/add-product", methods=["GET", "POST"])
def add_product_page():

    if request.method == "GET":
        return render_template("add_product.html")

    return save_product()


@app.route("/add_product", methods=["POST"])
def add_product():

    return save_product()


def save_product():

    name = request.form.get(
        "name", ""
    ).strip()

    category = request.form.get(
        "category", ""
    ).strip()

    unit = request.form.get(
        "unit", "piece"
    ).strip()

    barcode = request.form.get(
        "barcode", ""
    ).strip()

    try:

        purchase_price = float(
            request.form.get(
                "purchase_price", 0
            ) or 0
        )

        selling_price = float(
            request.form.get(
                "selling_price", 0
            ) or 0
        )

        stock = float(
            request.form.get(
                "stock", 0
            ) or 0
        )

    except ValueError:

        return "Invalid price or stock."

    if not name:
        return "Product name is required."

    if purchase_price < 0:
        return "Purchase price cannot be negative."

    if selling_price < 0:
        return "Selling price cannot be negative."

    if stock < 0:
        return "Stock cannot be negative."

    conn = get_db()

    conn.execute("""
        INSERT INTO products
        (
            name,
            category,
            unit,
            purchase_price,
            selling_price,
            stock,
            barcode
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        name,
        category,
        unit,
        purchase_price,
        selling_price,
        stock,
        barcode
    ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("home")
    )


# =========================================================
# PRODUCTS
# =========================================================

@app.route("/products")
def products():

    conn = get_db()

    products_list = conn.execute("""
        SELECT *
        FROM products
        ORDER BY id DESC
    """).fetchall()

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

    product = conn.execute("""
        SELECT *
        FROM products
        WHERE id = ?
    """, (
        id,
    )).fetchone()

    if product is None:

        conn.close()

        return "Product not found."

    if request.method == "GET":

        conn.close()

        return render_template(
            "edit_product.html",
            product=product
        )

    name = request.form.get(
        "name", ""
    ).strip()

    category = request.form.get(
        "category", ""
    ).strip()

    unit = request.form.get(
        "unit", "piece"
    ).strip()

    barcode = request.form.get(
        "barcode", ""
    ).strip()

    try:

        stock = float(
            request.form.get(
                "stock", 0
            ) or 0
        )

        purchase_price = float(
            request.form.get(
                "purchase_price", 0
            ) or 0
        )

        selling_price = float(
            request.form.get(
                "selling_price", 0
            ) or 0
        )

    except ValueError:

        conn.close()

        return "Invalid stock or price."

    if not name:

        conn.close()

        return "Product name is required."

    if stock < 0:

        conn.close()

        return "Stock cannot be negative."

    if purchase_price < 0 or selling_price < 0:

        conn.close()

        return "Price cannot be negative."

    conn.execute("""
        UPDATE products
        SET
            name = ?,
            category = ?,
            unit = ?,
            stock = ?,
            purchase_price = ?,
            selling_price = ?,
            barcode = ?
        WHERE id = ?
    """, (
        name,
        category,
        unit,
        stock,
        purchase_price,
        selling_price,
        barcode,
        id
    ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("home")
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

    conn.execute("""
        DELETE FROM products
        WHERE id = ?
    """, (
        id,
    ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("home")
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

    products = conn.execute("""
        SELECT *
        FROM products
        WHERE stock > 0
        ORDER BY name
    """).fetchall()

    conn.close()

    return render_template(
        "billing.html",
        products=products
    )


# =========================================================
# CREATE BILL
# =========================================================

@app.route(
    "/create_bill",
    methods=["POST"]
)
def create_bill():

    customer_name = request.form.get(
        "customer_name", ""
    ).strip()

    customer_mobile = request.form.get(
        "customer_mobile", ""
    ).strip()

    try:

        discount = float(
            request.form.get(
                "discount", 0
            ) or 0
        )

    except ValueError:

        discount = 0

    # Payment method
    payment_method = (
        request.form.get("payment_method")
        or request.form.get("payment_mode")
        or "Cash"
    ).strip()

    payment_mode = payment_method

    product_ids = request.form.getlist(
        "product_id"
    )

    quantities = request.form.getlist(
        "quantity"
    )

    if not product_ids:

        return "No products selected!"

    conn = get_db()

    cart = []

    subtotal = 0.0

    # =====================================================
    # READ CART
    # =====================================================

    for product_id, quantity_text in zip(
        product_ids,
        quantities
    ):

        try:

            quantity = float(
                quantity_text
            )

        except ValueError:

            continue

        if quantity <= 0:
            continue

        product = conn.execute("""
            SELECT *
            FROM products
            WHERE id = ?
        """, (
            product_id,
        )).fetchone()

        if product is None:
            continue

        current_stock = float(
            product["stock"] or 0
        )

        if quantity > current_stock:

            conn.close()

            return (
                f"Not enough stock for "
                f"{product['name']}. "
                f"Available stock: "
                f"{current_stock}"
            )

        price = float(
            product["selling_price"] or 0
        )

        amount = price * quantity

        subtotal += amount

        unit = (
            product["unit"]
            or "piece"
        )

        cart.append({

            "product_id":
                product["id"],

            "name":
                product["name"],

            "unit":
                unit,

            "price":
                price,

            "quantity":
                quantity,

            "amount":
                amount

        })

    if not cart:

        conn.close()

        return (
            "Please select at least one product."
        )

    # =====================================================
    # DISCOUNT
    # =====================================================

    if discount < 0:
        discount = 0

    if discount > subtotal:
        discount = subtotal

    total = subtotal - discount

    # =====================================================
    # BILL NUMBER
    # =====================================================

    last_bill = conn.execute("""
        SELECT id
        FROM bills
        ORDER BY id DESC
        LIMIT 1
    """).fetchone()

    if last_bill:

        bill_number = (
            f"INV-{last_bill['id'] + 1:05d}"
        )

    else:

        bill_number = "INV-00001"

    bill_date = datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    # =====================================================
    # SAVE BILL
    # =====================================================

    cursor = conn.execute("""
        INSERT INTO bills
        (
            bill_number,
            customer_name,
            customer_mobile,
            subtotal,
            discount,
            total,
            payment_mode,
            payment_method,
            bill_date
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        bill_number,
        customer_name,
        customer_mobile,
        subtotal,
        discount,
        total,
        payment_mode,
        payment_method,
        bill_date
    ))

    bill_id = cursor.lastrowid

    # =====================================================
    # SAVE BILL ITEMS
    # =====================================================

    for item in cart:

        conn.execute("""
            INSERT INTO bill_items
            (
                bill_id,
                product_id,
                product_name,
                unit,
                price,
                quantity,
                amount
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            bill_id,
            item["product_id"],
            item["name"],
            item["unit"],
            item["price"],
            item["quantity"],
            item["amount"]
        ))

        # Reduce stock

        conn.execute("""
            UPDATE products
            SET stock = stock - ?
            WHERE id = ?
        """, (
            item["quantity"],
            item["product_id"]
        ))

    # =====================================================
    # CREDIT / UDHAAR CUSTOMER
    # =====================================================

    if (
        payment_method.lower()
        in ["credit", "udhaar"]
        and customer_name
    ):

        existing_customer = None

        if customer_mobile:

            existing_customer = conn.execute("""
                SELECT id
                FROM customers
                WHERE mobile = ?
            """, (
                customer_mobile,
            )).fetchone()

        if existing_customer is None:

            try:

                conn.execute("""
                    INSERT INTO customers
                    (
                        name,
                        mobile
                    )
                    VALUES (?, ?)
                """, (
                    customer_name,
                    customer_mobile
                ))

            except sqlite3.IntegrityError:

                pass

    conn.commit()

    # =====================================================
    # GET BILL
    # =====================================================

    bill = conn.execute("""
        SELECT *
        FROM bills
        WHERE id = ?
    """, (
        bill_id,
    )).fetchone()

    items = conn.execute("""
        SELECT *
        FROM bill_items
        WHERE bill_id = ?
        ORDER BY id
    """, (
        bill_id,
    )).fetchall()

    conn.close()

    return render_template(
        "bill.html",
        bill=bill,
        items=items
    )


# =========================================================
# BILL HISTORY
# =========================================================

@app.route("/bills")
def bills():

    conn = get_db()

    bills_list = conn.execute("""
        SELECT *
        FROM bills
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "bills.html",
        bills=bills_list
    )


# =========================================================
# VIEW SINGLE BILL
# =========================================================

@app.route("/bill/<int:id>")
def view_bill(id):

    conn = get_db()

    bill = conn.execute("""
        SELECT *
        FROM bills
        WHERE id = ?
    """, (
        id,
    )).fetchone()

    if bill is None:

        conn.close()

        return "Bill not found."

    items = conn.execute("""
        SELECT *
        FROM bill_items
        WHERE bill_id = ?
        ORDER BY id
    """, (
        id,
    )).fetchall()

    conn.close()

    return render_template(
        "bill.html",
        bill=bill,
        items=items
    )


# =========================================================
# STOCK
# =========================================================

@app.route("/stock")
def stock_page():

    conn = get_db()

    products = conn.execute("""
        SELECT *
        FROM products
        ORDER BY name
    """).fetchall()

    conn.close()

    return render_template(
        "stock.html",
        products=products
    )


@app.route("/stock-old")
def stock():

    return stock_page()


# =========================================================
# ADD STOCK
# =========================================================

@app.route(
    "/add_stock",
    methods=["POST"]
)
def add_stock():

    product_id = request.form.get(
        "product_id"
    )

    try:

        quantity = float(
            request.form.get(
                "quantity", 0
            ) or 0
        )

        purchase_price = float(
            request.form.get(
                "purchase_price", 0
            ) or 0
        )

    except ValueError:

        return (
            "Invalid quantity or purchase price."
        )

    if quantity <= 0:

        return (
            "Quantity must be greater than 0."
        )

    conn = get_db()

    conn.execute("""
        UPDATE products
        SET
            stock = stock + ?,
            purchase_price = ?
        WHERE id = ?
    """, (
        quantity,
        purchase_price,
        product_id
    ))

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
        purchase_price,
        datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("stock_page")
    )


# =========================================================
# CUSTOMERS
# =========================================================

@app.route("/customers")
def customers():

    conn = get_db()

    customers_list = conn.execute("""
        SELECT
            c.id,
            c.name,
            c.mobile,
            c.address,

            COALESCE(
                SUM(
                    CASE
                        WHEN b.payment_mode
                        IN ('Credit', 'Udhaar')
                        THEN b.total
                        ELSE 0
                    END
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

        LEFT JOIN bills b
        ON b.customer_mobile = c.mobile

        GROUP BY c.id

        ORDER BY c.name

    """).fetchall()

    conn.close()

    return render_template(
        "customers.html",
        customers=customers_list
    )


# =========================================================
# CUSTOMER DETAILS / HISTORY
# =========================================================

@app.route("/customer/<int:customer_id>")
def customer_detail(customer_id):

    conn = get_db()

    customer = conn.execute("""
        SELECT *
        FROM customers
        WHERE id = ?
    """, (
        customer_id,
    )).fetchone()

    if customer is None:

        conn.close()

        return "Customer not found."

    customer_mobile = customer["mobile"] or ""
    customer_name = customer["name"] or ""

    # =====================================================
    # CUSTOMER CREDIT BILLS
    # =====================================================

    if customer_mobile:

        credit_bills = conn.execute("""
            SELECT *
            FROM bills
            WHERE customer_mobile = ?
            AND payment_method IN ('Credit', 'Udhaar')
            ORDER BY id DESC
        """, (
            customer_mobile,
        )).fetchall()

        total_credit = conn.execute("""
            SELECT COALESCE(SUM(total), 0)
            FROM bills
            WHERE customer_mobile = ?
            AND payment_method IN ('Credit', 'Udhaar')
        """, (
            customer_mobile,
        )).fetchone()[0]

    else:

        credit_bills = conn.execute("""
            SELECT *
            FROM bills
            WHERE customer_name = ?
            AND payment_method IN ('Credit', 'Udhaar')
            ORDER BY id DESC
        """, (
            customer_name,
        )).fetchall()

        total_credit = conn.execute("""
            SELECT COALESCE(SUM(total), 0)
            FROM bills
            WHERE customer_name = ?
            AND payment_method IN ('Credit', 'Udhaar')
        """, (
            customer_name,
        )).fetchone()[0]

    # =====================================================
    # CUSTOMER PAYMENTS
    # =====================================================

    payments = conn.execute("""
        SELECT *
        FROM payments
        WHERE customer_id = ?
        ORDER BY id DESC
    """, (
        customer_id,
    )).fetchall()

    # =====================================================
    # TOTAL PAYMENT
    # =====================================================

    total_payment = conn.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM payments
        WHERE customer_id = ?
    """, (
        customer_id,
    )).fetchone()[0]

    # =====================================================
    # CURRENT BALANCE
    # =====================================================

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
        balance=balance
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
        "name", ""
    ).strip()

    mobile = request.form.get(
        "mobile", ""
    ).strip()

    address = request.form.get(
        "address", ""
    ).strip()

    if not name:

        return "Customer name is required."

    conn = get_db()

    try:

        conn.execute("""
            INSERT INTO customers
            (
                name,
                mobile,
                address
            )
            VALUES (?, ?, ?)
        """, (
            name,
            mobile,
            address
        ))

        conn.commit()

    except sqlite3.IntegrityError:

        conn.close()

        return (
            "Customer with this mobile "
            "number already exists."
        )

    conn.close()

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
                "amount", 0
            ) or 0
        )

    except ValueError:

        return "Invalid payment amount."

    if amount <= 0:

        return "Invalid payment amount."

    conn = get_db()

    customer = conn.execute("""
        SELECT id
        FROM customers
        WHERE id = ?
    """, (
        customer_id,
    )).fetchone()

    if customer is None:

        conn.close()

        return "Customer not found."

    conn.execute("""
        INSERT INTO payments
        (
            customer_id,
            amount,
            payment_date
        )
        VALUES (?, ?, ?)
    """, (
        customer_id,
        amount,
        datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    ))

    conn.commit()
    conn.close()

    return redirect(
        url_for("customers")
    )


# =========================================================
# SALES REPORT
# =========================================================

@app.route("/sales-report")
def sales_report():

    conn = get_db()

    today = datetime.now().strftime("%Y-%m-%d")

    selected_date = request.args.get(
        "date",
        today
    )

    # Total sales
    total_sales = conn.execute("""
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
    """, (
        selected_date + "%",
    )).fetchone()[0]

    # Total bills
    total_bills = conn.execute("""
        SELECT COUNT(*)
        FROM bills
        WHERE bill_date LIKE ?
    """, (
        selected_date + "%",
    )).fetchone()[0]

    # Cash
    cash_sales = conn.execute("""
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        AND payment_method = 'Cash'
    """, (
        selected_date + "%",
    )).fetchone()[0]

    # UPI
    upi_sales = conn.execute("""
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        AND payment_method = 'UPI'
    """, (
        selected_date + "%",
    )).fetchone()[0]

    # Credit
    credit_sales = conn.execute("""
        SELECT COALESCE(SUM(total), 0)
        FROM bills
        WHERE bill_date LIKE ?
        AND payment_method = 'Credit'
    """, (
        selected_date + "%",
    )).fetchone()[0]

    # Bills list
    bills_list = conn.execute("""
        SELECT *
        FROM bills
        WHERE bill_date LIKE ?
        ORDER BY id DESC
    """, (
        selected_date + "%",
    )).fetchall()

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
# START APP
# =========================================================

if __name__ == "__main__":

    create_database()

    app.run(
        debug=True
    )